# Quickstart & Verification Guide: Feature 061

## 1. Prerequisite Spec Kit Validation

```bash
bash .specify/scripts/bash/check-prerequisites.sh --json --require-spec --include-tasks
.venv/bin/python -c "import json; json.load(open('specs/061-multisource-tool-context-closure/contracts/multisource-context.schema.json'))"
```

## 2. Targeted Feature Verification (`061` + Impacted Suites)

```bash
.venv/bin/python -m pytest \
  tests/unit/test_multisource_tool_context_061.py \
  tests/integration/test_multisource_closure_061.py \
  tests/unit/test_eyes_tools.py \
  tests/unit/test_inspection_primitives_059.py \
  tests/unit/test_kv_cache_and_budget_054.py \
  tests/unit/test_full_duration_gate_and_tier.py \
  tests/unit/test_long_video_scale_054.py \
  tests/contract/test_memory_recall_tool.py \
  -q
```

## 3. Repository Hard Gates (Mandatory Before Done)

```bash
export PATH="/opt/homebrew/bin:$PATH"
ruff check src tests
.venv/bin/python scripts/check_i18n.py --check
.venv/bin/python scripts/dispatch_fingerprint.py --check
.venv/bin/python scripts/check_session_architecture.py --check --tree WORKTREE
bash scripts/check-secrets.sh
```

## 4. Full Offline Unit & Contract Regression

```bash
.venv/bin/python -m pytest tests/unit tests/contract -q
```

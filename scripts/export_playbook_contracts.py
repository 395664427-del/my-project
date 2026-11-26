"""导出 030 的 Playbook / 节点 JSON Schema（模型是源，schema 是产物）。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from panoptes.agent.policy import PlaybookAgentPolicy
from panoptes.capabilities.nodes import NodeDescriptor
from panoptes.scenario.playbooks.schema import PackFlow


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="导出 Playbook 契约 JSON Schema")
    parser.add_argument("--out", default="specs/030-scenario-playbook/contracts")
    args = parser.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "packflow.schema.json").write_text(
        json.dumps(PackFlow.model_json_schema(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out / "node-descriptor.schema.json").write_text(
        json.dumps(NodeDescriptor.model_json_schema(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out / "agent-policy.schema.json").write_text(
        json.dumps(PlaybookAgentPolicy.model_json_schema(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"written: {out / 'packflow.schema.json'}")
    print(f"written: {out / 'node-descriptor.schema.json'}")
    print(f"written: {out / 'agent-policy.schema.json'}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

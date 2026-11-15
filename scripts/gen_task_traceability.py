"""T138：任务 → FR/SC 追溯（`traceability.json`）。

从 `tasks.md` 的 `- [X] Txxx ...` 行提取任务号与勾选状态，从 `spec.md` 提取
`**FR-xxx**` / `**SC-xxx**`，按编号在任务正文中出现与否建立映射；输出：
- `tasks[]`：{id, checked, fr[], sc[]}
- `unmapped_fr[]`：没有任何任务引用的 FR（MUST 漏挂）
- `unmapped_sc[]`
- `summary`

只读 spec/tasks，不改任何文件；`--check` 在有未映射 MUST 时非零退出。
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TASKS = REPO / "specs/033-agent-capability-system/tasks.md"
SPEC = REPO / "specs/033-agent-capability-system/spec.md"
OUT = REPO / "specs/033-agent-capability-system/traceability.json"

TASK_RE = re.compile(r"^- \[( |X|x)\] (T\d{3})\b(.*)$")
FR_RE = re.compile(r"\*\*(FR-\d{3}[a-z]?)\*\*")
SC_RE = re.compile(r"\*\*(SC-\d{3})\*\*")


def parse(tasks_text: str, spec_text: str) -> dict:
    fr_ids = list(dict.fromkeys(FR_RE.findall(spec_text)))
    sc_ids = list(dict.fromkeys(SC_RE.findall(spec_text)))
    tasks: list[dict] = []
    for line in tasks_text.splitlines():
        match = TASK_RE.match(line.strip())
        if not match:
            continue
        checked = match.group(1).lower() == "x"
        task_id = match.group(2)
        body = line
        fr = [item for item in fr_ids if item in body]
        sc = [item for item in sc_ids if item in body]
        tasks.append({"id": task_id, "checked": checked, "fr": fr, "sc": sc,
                      "text": body.strip()[:400]})
    referenced_fr = {item for task in tasks for item in task["fr"]}
    referenced_sc = {item for task in tasks for item in task["sc"]}
    return {
        "schema_version": "traceability/1",
        "source": {"tasks": str(TASKS.relative_to(REPO)),
                   "spec": str(SPEC.relative_to(REPO))},
        "tasks": tasks,
        "unmapped_fr": [item for item in fr_ids if item not in referenced_fr],
        "unmapped_sc": [item for item in sc_ids if item not in referenced_sc],
        "summary": {"tasks": len(tasks), "checked": sum(1 for t in tasks if t["checked"]),
                    "fr": len(fr_ids), "sc": len(sc_ids),
                    "fr_referenced": len(referenced_fr),
                    "sc_referenced": len(referenced_sc)},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="033 任务追溯生成器")
    parser.add_argument("--check", action="store_true", help="有未映射 FR/SC 时非零退出")
    parser.add_argument("--out", default=str(OUT))
    args = parser.parse_args(argv)
    data = parse(TASKS.read_text(encoding="utf-8"), SPEC.read_text(encoding="utf-8"))
    Path(args.out).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                              encoding="utf-8")
    summary = data["summary"]
    print(f"tasks={summary['tasks']} checked={summary['checked']} "
          f"fr={summary['fr_referenced']}/{summary['fr']} "
          f"sc={summary['sc_referenced']}/{summary['sc']}")
    if data["unmapped_fr"]:
        print("unmapped FR:", ", ".join(data["unmapped_fr"]))
    if data["unmapped_sc"]:
        print("unmapped SC:", ", ".join(data["unmapped_sc"]))
    if args.check and (data["unmapped_fr"] or data["unmapped_sc"]):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

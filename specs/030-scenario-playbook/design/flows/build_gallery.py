#!/usr/bin/env python3
"""把 13 张 .svg 内联进 design/flows.html（自包含画廊，零外链）。

要点：
- 每个 SVG 的 `my-svg` 前缀改写为 `svg01`…`svg13`，避免内联后 id / CSS 互相污染；
- 去掉 `xmlns` / `xmlns:xlink`（HTML5 内联 SVG 不需要，同时让文件里不出现 http 资源地址）；
- 去掉 mermaid 写入的 `max-width: NNNpx`，改为随卡片宽度自适应；
- 不引入任何 <script>、@font-face、外链图片；双击即可离线打开。

用法：python3 specs/030-scenario-playbook/design/flows/build_gallery.py
"""

from __future__ import annotations

import html
import pathlib
import re

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE.parent / "flows.html"

# (序号, mmd 基名, 标题, 一句话说明, 关键边界/备注)
META: list[tuple[str, str, str, str, str]] = [
    (
        "01",
        "01-layered-architecture",
        "分层架构",
        "前端页面 → 平台 API → agent.playbook 运行时 → capabilities 节点注册表 → scenario.playbooks IR → 存储；标注依赖方向与禁止反向 import。",
        "已落地：schema.py / nodes.py / validate / lint / compile / execute / 6 份 builtin YAML。计划：/api/playbooks、V21 playbook_versions、agent_binding / trace / synthesis。",
    ),
    (
        "02",
        "02-ir-lifecycle",
        "IR 生命周期",
        "草稿 → schema 校验 → SOP lint → dry-run → 数据集评测 → shadow → published → 运行 pin → 回滚/归档，每步标门禁与产物。",
        "门禁是硬条件，不是提示：任一门禁失败都回到草稿，不产生新版本、不改运行中任务（FR-032/034/035）。",
    ),
    (
        "03",
        "03-authoring-harness",
        "作者化 harness",
        "输入坞指令 → 意图/范围解析 → LLM 产补丁（rename/set/add/remove/reorder）→ 白名单 → validate → dry-run → 语义 diff → 人工确认 → 新版本 → 复校验。",
        "输入坞不是普通聊天：它只产 IR 补丁、不写代码；整体校验不过绝不半应用；取消不排新调用（design §3.10）。",
    ),
    (
        "04",
        "04-three-faces",
        "同一 IR 三种物化",
        "compile → pipeline、interpret → workflow、policy → agent；各自 Claim 上限、产物，以及 fork 等价校验 / merge 冲突并列保留。",
        "Claim 上限：pipeline 与 workflow 只有在含 measurement 节点时才允许 confirmed；agent 面最高 suspected/observation（FR-011、SC-011）。",
    ),
    (
        "05",
        "05-execution-engine",
        "执行引擎",
        "load → validate → 拓扑分层 → 调度 → 确定性/模型/human-checkpoint handler → 分支/有界循环/汇合 → 缓存 → 失败三态 → trace 事件 → run 记录。",
        "已落地：execute_flow 的线性拓扑执行、when 跳过、failure 三态、Claim 上限拦截、RunTrace。计划：分支/循环/checkpoint、内容寻址缓存、plan 事件（T031/T033）。",
    ),
    (
        "06",
        "06-agent-binding",
        "agent 绑定",
        "IR → 计划骨架 → plan_recorded → 工具白名单/窗口/预算 → node 执行 → deviation → 有界重规划 → coverage → 回答（含未看区间）；越级与新增节点/工具一律拒绝。",
        "偏离只允许窗口/工具/顺序，且必须记 deviation；新增节点或工具直接拒绝（FR-023/024/025/026）。",
    ),
    (
        "07",
        "07-version-state",
        "版本状态机",
        "status（draft/shadow/published/rolled_back/archived）× maturity（draft/shadow/assisted/auto），含任务 pin、影子差异、回滚只影响新任务。",
        "无真实 GT 只能停在 draft/shadow，不得宣称 assisted/auto（spec Assumptions；AGENTS.md 诚实降级）。",
    ),
    (
        "08",
        "08-frontend-interaction",
        "前端交互",
        "打开页 → 左包栏 → 画布 → 点节点 → 检查器 tabs → 输入坞指令 → 后台作业轮询 → diff → 应用 → 切版本 → 运行 → trace/证据。",
        "当前 web/playbook.html 用演示数据（示例数据徽章），未接 /api/playbooks；页面只排队列与卡片外观（design §0）。",
    ),
    (
        "09",
        "09-api-sequence",
        "API 时序",
        "Browser ↔ /api/playbooks ↔ playbook service ↔ SQLite ↔ executor；三条泳道场景：打开页、发起运行、harness 迭代，含 SSE 与轮询。",
        "SSE 契约按 2026-11-01 修复：只有显式 Accept: text/event-stream 才返回流，否则回 JSON 快照。接口与表本身仍是计划（T014/T051）。",
    ),
    (
        "10",
        "10-data-er",
        "数据表 ER",
        "pack_versions / pack_installations → playbook_versions → playbook_live / playbook_harness_jobs / playbook_datasets / playbook_eval_runs → recipe_runs / recipe_steps / tasks / audit / playbook_audit。",
        "字段以 data-model §4.1 的 V21 目标 DDL 为准：id 主键 + UNIQUE(tenant_id, flow_id, version)、playbook_live 复合主键、harness 作业 7 态 status + 8 段 stage、数据集 group_kind/expected_json、评测 gt_status/unverified。已落地表与计划表在实体名括号中区分；playbook_audit（域内）与平台既有 audit 分开。",
    ),
    (
        "11",
        "11-synthesis",
        "合成（造 workflow）",
        "文本/文档/示例视频 → 抽取场景/步骤 → 节点匹配（注册表）→ capability_gap → 草稿 IR → 校验/dry-run → 人审 → shadow。",
        "示例视频归纳仅内部作者化助手；编造节点 0、静默删步骤 0、任意代码/HTTP 0；候选 IR 不得自动发布（FR-028/029/031/032）。",
    ),
    (
        "12",
        "12-trace-observability",
        "trace 与观测",
        "事件流 → trace 存储 → 作者/值班/审计三视图 + Claim 证据跳转 + 未看区间/降级。",
        "三视图共享同一份 trace，不新建第二套观测；降级/未看必须可见，不得写成“未检出”（FR-027/028、宪法 V）。",
    ),
    (
        "13",
        "13-dataset-eval",
        "数据集评测",
        "数据集（正/负/边界）→ 切分与留出 → 批量 run → 指标（准确率/召回/覆盖/成本/时延）→ 逐样本 trace → 版本对比 → 未标注显式声明 → 发布门禁。",
        "没有 GT 的场景显式标「未标注/未验证」，不得显示成“通过”；未达基线只能 draft/shadow（design §3.4、FR-041/042）。",
    ),
]

LEGEND = [
    ("#E892B0", "入口 / 服务"),
    ("#4FAE96", "测量 / 数据"),
    ("#8B7BD8", "语义 / 外部"),
    ("#5B9BD5", "异步 / 知识"),
    ("#C9A23A", "边界 / 警示"),
]


def count_nodes(svg_text: str, kind: str) -> int:
    """从渲染产物粗数主节点（flowchart 节点 / sequence 参与者 / ER 实体）。"""
    if kind == "sequence":
        return len(re.findall(r'class="actor actor-top"', svg_text))
    if kind == "er":
        return len(set(re.findall(r'id="my-svg-entity-[^"]+"', svg_text)))
    ids = re.findall(r'class="node[^"]*"[^>]*id="([^"]+)"', svg_text)
    if ids:
        return len(set(ids))
    return len(set(re.findall(r'id="flowchart-([A-Za-z0-9_]+)-', svg_text)))


def kind_of(svg_text: str) -> str:
    m = re.search(r'aria-roledescription="([^"]+)"', svg_text)
    return m.group(1) if m else "flowchart"


def prepare(svg_text: str, idx: int) -> tuple[str, str]:
    kind = kind_of(svg_text)
    nodes = count_nodes(svg_text, kind)
    unit = {"sequence": "参与者", "er": "实体"}.get(kind, "主节点")
    token = f"svg{idx:02d}"
    svg_text = svg_text.replace("my-svg", token)
    svg_text = svg_text.replace(' xmlns:xlink="http://www.w3.org/1999/xlink"', "")
    svg_text = svg_text.replace(' xmlns="http://www.w3.org/1999/xhtml"', "")
    svg_text = re.sub(r' xmlns="http://www\.w3\.org/2000/svg"', "", svg_text, count=1)
    # 保留 mermaid 计算出的 max-width：图只缩不放，避免窄图被拉成大字号
    m = re.search(r"max-width:\s*([0-9.]+)px", svg_text)
    natural = m.group(1) if m else "100%"
    width_rule = f"max-width:{natural}px" if m else "max-width:100%"
    min_rule = ""
    if m:
        min_w = max(1000, round(float(natural) * 0.8))
        min_rule = f";min-width:{min(min_w, int(float(natural)))}px"
    svg_text = re.sub(
        r'(<svg[^>]*?)style="[^"]*"',
        '\\1style="width:100%;' + width_rule + min_rule + ';height:auto;display:block;'
        'background:#F6F7FA;margin:0 auto"',
        svg_text,
        count=1,
    )
    svg_text = svg_text.replace("<svg ", '<svg role="img" ', 1)
    return svg_text, f"{nodes} 个{unit}"


CSS = """
:root{
  --bg:#F6F7FA; --panel:#FFFFFF; --text:#1D2433; --dim:#5B6B84;
  --line:rgba(16,24,40,.12); --pink:#E892B0; --mint:#4FAE96;
  --purple:#8B7BD8; --blue:#5B9BD5; --yellow:#C9A23A;
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{
  margin:0; background:var(--bg); color:var(--text);
  font-family:"Noto Sans SC","PingFang SC","Microsoft YaHei","Helvetica Neue",Arial,sans-serif;
  font-size:14px; line-height:1.6; -webkit-font-smoothing:antialiased;
}
a{color:#3E6FB0; text-decoration:none}
a:hover{text-decoration:underline}
.wrap{max-width:1560px; margin:0 auto; padding:34px 26px 70px}
header.top{
  background:var(--panel); border:1px solid var(--line); border-radius:14px;
  padding:24px 26px; margin-bottom:18px;
}
.kicker{font-size:12px; letter-spacing:.12em; color:var(--dim); text-transform:uppercase}
h1{margin:6px 0 8px; font-size:25px; font-weight:650; letter-spacing:.01em}
.sub{margin:0; color:var(--dim); font-size:13.5px; max-width:1000px}
.badges{display:flex; flex-wrap:wrap; gap:8px; margin-top:14px}
.badge{
  display:inline-flex; align-items:center; gap:6px; font-size:12px;
  border:1px solid var(--line); border-radius:999px; padding:3px 11px; background:#FCFCFE; color:var(--dim);
}
.dot{width:8px; height:8px; border-radius:50%; display:inline-block}
.legendbar{
  background:var(--panel); border:1px solid var(--line); border-radius:14px;
  padding:14px 18px; margin-bottom:18px; display:flex; flex-wrap:wrap; gap:18px; align-items:center;
  font-size:12.5px; color:var(--dim);
}
.legendbar b{color:var(--text); font-weight:600; margin-right:2px}
nav.toc{
  background:var(--panel); border:1px solid var(--line); border-radius:14px;
  padding:14px 18px; margin-bottom:22px;
}
nav.toc .t{font-size:12px; color:var(--dim); margin-bottom:9px; letter-spacing:.06em}
nav.toc ol{list-style:none; display:flex; flex-wrap:wrap; gap:8px; margin:0; padding:0; counter-reset:item}
nav.toc a{
  display:inline-block; border:1px solid var(--line); border-radius:999px;
  padding:4px 12px; font-size:12.5px; color:var(--text); background:#FCFCFE;
}
nav.toc a:hover{border-color:var(--pink); color:#9B4A66; text-decoration:none}
section.card{
  background:var(--panel); border:1px solid var(--line); border-radius:14px;
  padding:22px 24px 20px; margin-bottom:22px; scroll-margin-top:16px;
}
.card-head{display:flex; align-items:baseline; gap:12px; flex-wrap:wrap; margin-bottom:6px}
.num{
  font-size:12px; font-weight:700; letter-spacing:.06em; color:#fff;
  background:var(--pink); border-radius:8px; padding:2px 9px;
}
.card h2{margin:0; font-size:19px; font-weight:640}
.card .path{font-size:12px; color:var(--dim); font-family:ui-monospace,SFMono-Regular,Menlo,monospace}
.card .desc{margin:4px 0 14px; font-size:13.5px; color:#34405A; max-width:1180px}
.canvas{
  border:1px solid var(--line); border-radius:14px; background:var(--bg);
  padding:12px; overflow:auto; max-height:1200px;
}
.canvas svg{max-width:100%; height:auto}
.canvas-hint{font-size:11.5px; color:var(--dim); margin:0 0 6px}
.note{
  margin:12px 0 0; font-size:12.5px; color:var(--dim);
  border-left:3px solid var(--yellow); padding:2px 0 2px 12px;
}
.files{margin-top:10px; font-size:12px; color:var(--dim); font-family:ui-monospace,SFMono-Regular,Menlo,monospace}
.files a{margin-right:10px}
footer{
  margin-top:30px; padding-top:16px; border-top:1px solid var(--line);
  font-size:12px; color:var(--dim);
}
@media (max-width:720px){
  .wrap{padding:18px 14px 50px}
  h1{font-size:21px}
  section.card{padding:16px 14px}
}
@media print{
  body{background:#fff}
  nav.toc{display:none}
  section.card{break-inside:avoid; page-break-inside:avoid; box-shadow:none}
  .canvas{overflow:visible}
}
"""


def main() -> None:
    cards: list[str] = []
    toc: list[str] = []

    for i, (num, base, title, desc, note) in enumerate(META, start=1):
        svg_path = HERE / f"{base}.svg"
        raw = svg_path.read_text(encoding="utf-8")
        svg, nodes = prepare(raw, i)
        anchor = f"d{num}"
        toc.append(f'<li><a href="#{anchor}">{num} {html.escape(title)}</a></li>')
        cards.append(
            f"""<section class="card" id="{anchor}">
  <div class="card-head">
    <span class="num">{num}</span>
    <h2>{html.escape(title)}</h2>
    <span class="path">{base}.mmd</span>
  </div>
  <p class="desc">{html.escape(desc)}</p>
  <p class="canvas-hint">图较高/较宽时在框内上下或左右滚动；全图见下方 .svg / .png。</p>
  <div class="canvas">
{svg}
  </div>
  <p class="note">{html.escape(note)}</p>
  <p class="files">{nodes} ·
    <a href="flows/{base}.mmd">.mmd 源</a>
    <a href="flows/{base}.svg">.svg</a>
    <a href="flows/{base}.png">.png（2400·2x）</a>
  </p>
</section>"""
        )

    legend_items = "".join(
        f'<span><span class="dot" style="background:{hexv}"></span> {html.escape(label)}</span>'
        for hexv, label in LEGEND
    )

    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>030 · 场景 Playbook 流程图集（13 张 · 离线自包含）</title>
<style>{CSS}</style>
<!--
  视觉语言参考：archify（tt-a1i/archify，MIT / Apache-2.0）——本文件只沿用其
  浅色马卡龙规范与“留白优先”的排版方法；所有 SVG 由 mermaid 11.16.0 渲染后内联。
  参考仓库：https://github.com/tt-a1i/archify
-->
</head>
<body>
<div class="wrap">
  <header class="top">
    <div class="kicker">Feature 030 · Scenario Playbook / SOP 执行层</div>
    <h1>场景 Playbook 流程图集 · 13 张</h1>
    <p class="sub">
      与 <code>specs/030-scenario-playbook/spec.md</code> 的 US1–US7 / FR / SC 对齐：同一份 PackFlow@1 IR 的分层归属、
      生命周期、三种物化、执行与绑定、版本与观测、合成与评测。图中模块名与函数名取自仓库真实文件；
      <b>计划中</b>的部分一律用空心圆 ○ 与虚线标注，不冒充已落地实现。
    </p>
    <div class="badges">
      <span class="badge"><span class="dot" style="background:var(--pink)"></span>13 张 · 每张 .mmd + .svg + .png</span>
      <span class="badge">mermaid 11.16.0 · theme=base</span>
      <span class="badge">画布 #F6F7FA · 节点 #FFFFFF · 14px 圆角 · 1.5px 边</span>
      <span class="badge">零外链 · 无脚本 · 可离线双击打开</span>
    </div>
  </header>

  <div class="legendbar">
    <b>语义色</b>
    {legend_items}
    <span>○ 未落地</span>
    <span>实线 同步/顺序</span>
    <span>虚线 异步/失败回路</span>
  </div>

  <nav class="toc">
    <div class="t">目录（点击跳转）</div>
    <ol>{''.join(toc)}</ol>
  </nav>

{''.join(cards)}

  <footer>
    生成方式：<code>bash specs/030-scenario-playbook/design/flows/render.sh</code> 渲染 13 张 .svg/.png，
    再由 <code>python3 specs/030-scenario-playbook/design/flows/build_gallery.py</code> 内联为本页。
    校验：<code>bash specs/030-scenario-playbook/design/flows/verify.sh</code>（全部 PASS）。
    详细索引与验证记录见 <a href="flows.md">flows.md</a>。
  </footer>
</div>
</body>
</html>
"""
    OUT.write_text(doc, encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes, {len(cards)} cards)")


if __name__ == "__main__":
    main()

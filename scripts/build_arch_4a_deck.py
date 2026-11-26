#!/usr/bin/env python3
"""Build the Video Arts 4A-architecture status deck (Chinese + English) as native PPTX.

Mirrors the layered diagram in docs/agentic-video-platform/architecture-4a.html,
with content taken from AGENTS.md "当前真实状态" + a source review (2026-10-30).

    python scripts/build_arch_4a_deck.py

Writes docs/agentic-video-platform/architecture-4a-zh.pptx and -en.pptx.
"""

from __future__ import annotations

import os

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_LINE_DASH_STYLE
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, os.pardir, "docs", "agentic-video-platform")

# ---------------------------------------------------------------- palette ----
INK = RGBColor(0x18, 0x20, 0x2B)
MUTED = RGBColor(0x65, 0x71, 0x84)
FAINT = RGBColor(0x8C, 0x97, 0xA8)
BORDER = RGBColor(0xDD, 0xE2, 0xEA)
RULE = RGBColor(0xE6, 0xEA, 0xF1)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
PAPER = RGBColor(0xF7, 0xF8, 0xFA)
OK = RGBColor(0x2F, 0x85, 0x5A)
PART = RGBColor(0xB0, 0x73, 0x18)
PLAN = RGBColor(0x7C, 0x3A, 0xED)
PRIMARY = RGBColor(0x2F, 0x6F, 0xED)
S1 = RGBColor(0x64, 0x74, 0x8B)
S2 = RGBColor(0xB7, 0x79, 0x1F)
S3 = RGBColor(0x2F, 0x85, 0x5A)
S4 = RGBColor(0x7C, 0x3A, 0xED)
S5 = RGBColor(0xDA, 0x27, 0x77)
S6 = RGBColor(0x0E, 0x74, 0x90)

ST_COLOR = {"ok": OK, "part": PART, "plan": PLAN}
ST_DOT = {"ok": "\u25cf", "part": "\u25cf", "plan": "\u25cb"}


def mix(a: RGBColor, b: RGBColor, t: float) -> RGBColor:
    """t=0 -> a, t=1 -> b."""
    return RGBColor(*(round(a[i] + (b[i] - a[i]) * t) for i in range(3)))


# ----------------------------------------------------------------- fonts ----
def families(lang: str) -> tuple[str, str]:
    if lang == "zh":
        return "Helvetica Neue", "PingFang SC"
    return "Helvetica Neue", "Helvetica Neue"


# ------------------------------------------------------------------ text ----
def text_width(s: str, pt: float) -> float:
    """Rough advance width in inches (CJK = 1 em, latin ~0.55 em)."""
    return sum(
        pt * 0.0139 if ord(c) > 0x2D00 else pt * 0.0139 * 0.56 for c in s
    )


def textbox(slide, x, y, w, h, anchor=MSO_ANCHOR.TOP):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    return tf


def style(run, lang, size, color, bold=False, spc=None, line=None):
    fam_latin, fam_ea = families(lang)
    f = run.font
    f.size = Pt(size)
    f.bold = bold
    f.color.rgb = color
    f.name = fam_latin
    rPr = run._r.get_or_add_rPr()
    if line is not None:
        u = rPr.makeelement(qn("a:u"), {"val": line})
        rPr.append(u)
    ea = rPr.find(qn("a:ea"))
    if ea is None:
        ea = rPr.makeelement(qn("a:ea"), {})
        latin = rPr.find(qn("a:latin"))
        if latin is not None:
            latin.addnext(ea)
        else:
            rPr.append(ea)
    ea.set("typeface", fam_ea)
    if spc:
        rPr.set("spc", str(int(spc * 100)))


def para(tf, idx=0, align=PP_ALIGN.LEFT, space_before=0, line=1.0):
    p = tf.paragraphs[idx]
    p.alignment = align
    p.line_spacing = line
    p.space_before = Pt(space_before)
    p.space_after = Pt(0)
    return p


def put(tf, parts, lang, size, color, bold=False, align=PP_ALIGN.LEFT,
        space_before=0, line=1.0, spc=None):
    """parts: str, or list of (text, {overrides}) tuples."""
    p = para(tf, 0, align, space_before, line)
    if isinstance(parts, str):
        parts = [(parts, {})]
    for txt, ov in parts:
        r = p.add_run()
        r.text = txt
        style(r, lang, ov.get("size", size), ov.get("color", color),
              ov.get("bold", bold), ov.get("spc", spc), ov.get("line"))
    return p


def label(slide, x, y, w, h, parts, lang, size, color, bold=False,
          align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, line=1.0, spc=None):
    tf = textbox(slide, x, y, w, h, anchor)
    put(tf, parts, lang, size, color, bold, align, line=line, spc=spc)
    return tf


# ---------------------------------------------------------------- shapes ----
def shape(slide, kind, x, y, w, h, fill=None, line_color=None, line_w=0.75,
          radius=0.05, dash=False):
    sh = slide.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
    # Drop the inherited shape style: its effectRef restores a theme shadow that an
    # empty effectLst does not override in every renderer (LibreOffice keeps it).
    style_el = sh._element.find(qn("p:style"))
    if style_el is not None:
        sh._element.remove(style_el)
    sh.shadow.inherit = False
    if kind == MSO_SHAPE.ROUNDED_RECTANGLE and radius:
        sh.adjustments[0] = min(0.5, radius / min(w, h))
    if fill is None:
        sh.fill.background()
    else:
        sh.fill.solid()
        sh.fill.fore_color.rgb = fill
    if line_color is None:
        sh.line.fill.background()
    else:
        sh.line.color.rgb = line_color
        sh.line.width = Pt(line_w)
        if dash:
            sh.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    sh.text_frame.word_wrap = True
    sh.text_frame.auto_size = MSO_AUTO_SIZE.NONE
    sh.text_frame.margin_left = sh.text_frame.margin_right = 0
    sh.text_frame.margin_top = sh.text_frame.margin_bottom = 0
    sh.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    return sh


def hline(slide, x, y, w, color=RULE, width=0.75):
    ln = slide.shapes.add_connector(1, Inches(x), Inches(y), Inches(x + w), Inches(y))
    ln.line.color.rgb = color
    ln.line.width = Pt(width)
    return ln


# ---------------------------------------------------------------- content ----
# Each node: (status, zh title/desc, en title/desc). "\\n" forces a title break.
LAYERS = [
    {
        "key": "entry",
        "color": S1,
        "zh": "入口层", "en": "Entry",
        "kind": "grid",
        "nodes": [
            ("ok", ("Web 工作台", "22 页 · 对话 / 检索 / 任务 / 报告"),
                   ("Web workbench", "22 pages · chat / search / tasks / reports")),
            ("ok", ("REST API", "对话 / 检索 / 并行 / trace"),
                   ("REST API", "chat / search / parallel / trace")),
            ("ok", ("CLI", "任务 / agent / eval 子命令"),
                   ("CLI", "tasks / agent / eval")),
            ("part", ("MCP / A2A", "最小适配器 · 未验证互通"),
                     ("MCP / A2A", "minimal adapters · unverified")),
            ("ok", ("多模态输入", "文 / 图 / 视频 · 会话视频沿用"),
                   ("Multimodal input", "text / image / video · session video carried")),
        ],
    },
    {
        "key": "agent",
        "color": S2,
        "zh": "Agent 层", "en": "Agent",
        "kind": "flow",
        "nodes": [
            ("ok", ("意图 A0–A4", "档位 · 计划确认"),
                   ("Intent A0–A4", "tier · plan confirm")),
            ("ok", ("规划", "预览 · 确认 · 关联任务"),
                   ("Plan", "preview · confirm · task link")),
            ("part", ("执行", "Recipe 路由 · 不驱动引擎"),
                     ("Execute", "recipes route · engine unchanged")),
            ("ok", ("证据", "Observation · Claim"),
                   ("Evidence", "observation · claim")),
            ("ok", ("合成", "答案 · 报告 · 引用"),
                   ("Synthesize", "answer · report · citations")),
        ],
        "chips": [
            ("part", ("记忆", "分段记忆"), ("Memory", "segment memory")),
            ("ok", ("深推理", "三轮控制器"), ("Deep reasoning", "3-round controller")),
            ("ok", ("harness", "策略 · 预算 · 轨迹"), ("harness", "policy · budget · trace")),
            ("part", ("写操作确认", "chat 工具桥待接"),
                     ("Write confirm", "chat tool bridge pending")),
        ],
    },
    {
        "key": "capability",
        "color": S3,
        "zh": "能力层", "en": "Capability",
        "kind": "grid",
        "nodes": [
            ("ok", ("Search", "词法 + 视觉 + RRF"),
                   ("Search", "lexical + visual + RRF")),
            ("ok", ("Video", "帧 / 片段 / segments"),
                   ("Video", "frames / clips / segments")),
            ("part", ("Perception", "检测 · 跟踪 · 接触"),
                     ("Perception", "detect · track · contact")),
            ("part", ("Parallel / Superpod", "任务图 · tile · 覆盖"),
                     ("Parallel / Superpod", "task graph · tiles · coverage")),
            ("plan", ("Knowledge", "法规 / SOP / 案例"),
                     ("Knowledge", "regulations / SOP / cases")),
            ("plan", ("Sensor", "水位 / IoT / GIS"),
                     ("Sensor", "water level / IoT / GIS")),
            ("part", ("Action", "提议 + 确认 · 桥未完"),
                     ("Action", "propose + confirm · bridge open")),
        ],
    },
    {
        "key": "skills",
        "color": S4,
        "zh": "技能层", "en": "Skills",
        "kind": "grid",
        "nodes": [
            ("ok", ("traffic.\ndeep_anomaly.v1", "L0→P2→P6 全链路"),
                   ("traffic.\ndeep_anomaly.v1", "L0→P2→P6 end to end")),
            ("ok", ("investigation.\nmulti_video.v1", "多视频 dossier"),
                   ("investigation.\nmulti_video.v1", "multi-video dossier")),
            ("plan", ("water_level.\nprobe.v1", "水位草案"),
                     ("water_level.\nprobe.v1", "water-level draft")),
            ("part", ("flow_stats.\nledger.v1", "道口统计 · 桥待接"),
                     ("flow_stats.\nledger.v1", "crossing stats · bridge open")),
            ("ok", ("zone_intrusion.\nwatch.v1", "区域闯入 · 区域预设"),
                   ("zone_intrusion.\nwatch.v1", "zone intrusion · presets")),
            ("part", ("superpod.\nscan.v1", "并行粗扫 · 视频/图像可提交"),
                     ("superpod.\nscan.v1", "parallel scan · video/image submit")),
        ],
    },
    {
        "key": "packs",
        "color": S5,
        "zh": "领域包", "en": "Domain packs",
        "kind": "grid",
        "nodes": [
            ("ok", ("traffic", "5 场景包 · 交通全场景"),
                   ("traffic", "5 scenario packs · traffic")),
            ("plan", ("water_level", "草案（draft）"),
                     ("water_level", "draft only")),
            ("plan", ("其余 7 个领域", "安防 / 教育 / 体育 / 制造…"),
                     ("Other 7 domains", "security / education / sports / making…")),
        ],
    },
    {
        "key": "data",
        "color": S6,
        "zh": "数据与治理", "en": "Data & governance",
        "kind": "grid",
        "nodes": [
            ("ok", ("Retrieval Index", "omni_v1 · RRF · 迁移 V15"),
                   ("Retrieval Index", "omni_v1 · RRF · migration V15")),
            ("ok", ("Observation / Claim", "证据 · 结论 · 引用"),
                   ("Observation / Claim", "evidence · claims · citations")),
            ("ok", ("Run / Audit / Budget", "运行 · 审计 · 预算留痕"),
                   ("Run / Audit / Budget", "runs · audit · budget trace")),
            ("part", ("Superpod Runs", "V16 三表 + V17 媒体 · artifacts"),
                     ("Superpod Runs", "V16 + V17 media · artifacts")),
            ("ok", ("存储", "PostgreSQL · var/ · vault"),
                   ("Storage", "PostgreSQL · var/ · vault")),
        ],
    },
]

SPECS = [
    ("001", "ok", "管线引擎 / 公路风险", "Pipeline engine / road risk",
     "抛洒物 ~7s、逆行 ~20s 本机实跑；多摄像头轨迹、3–5min 长时深析未做。",
     "Spill ~7s and wrong-way ~20s run locally; multi-camera tracks and 3–5 min deep analysis are not built."),
    ("002", "part", "Agent 运行时", "Agent runtime",
     "harness / ReAct / P2 裁决落库；跨轮上下文引擎、任务规划未落地；事件级召回未达 SC-001。",
     "harness / ReAct / P2 adjudication persisted; cross-turn context engine and planning missing; event recall misses SC-001."),
    ("003", "ok", "平台后端", "Platform backend",
     "功能完整；云部署安全门已补齐（SSRF / 限流 / Cookie / 子进程隔离 / Compose 收口）。",
     "Feature-complete; cloud security gates closed (SSRF, rate limit, cookies, subprocess isolation, compose)."),
    ("004", "part", "检索", "Retrieval",
     "文本 + 视觉检索落地（omni_v1 默认）；音频塔、pgvector、原生视频向量、语义去重未做；阈值未标定。",
     "Text + visual retrieval shipped (omni_v1 default); no audio tower, pgvector, native video vectors or dedup; thresholds uncalibrated."),
    ("005", "ok", "指挥中心 Web", "Command-centre web",
     "22 个静态页面 + 检索空间视图；A2UI 组件注册表 / UISpec 仍是规划。",
     "22 static pages plus the retrieval space view; A2UI component registry / UISpec are still planned."),
    ("006", "plan", "评测与场景包", "Evaluation & scenario packs",
     "规格阶段；fixture 级门禁散布在 008/012/013/014，真实 GT 评测集未建。",
     "Spec stage; fixture gates are scattered across 008/012/013/014 and no real GT evaluation set exists."),
    ("007", "part", "账号与模型档案", "Accounts & model profiles",
     "账号 / 租户 / 模型档案在用；pack 级权限、租户私有 pack 仍是规划。",
     "Accounts, tenants and model profiles in use; per-pack permissions and tenant-private packs are planned."),
    ("008", "part", "交通事故识别质量", "Traffic accident quality",
     "感知骨架 + 正负样本验证过；D-FINE 权重、30 段 VRU 召回、真实 60 段分层评测未做。",
     "Perception skeleton validated on positive/negative clips; D-FINE weights, 30-clip VRU recall and the 60-clip stratified eval are not done."),
    ("009", "plan", "召回分析", "Recall analysis",
     "无实现状态记录；召回会话 / gallery 未落地。",
     "No implementation status recorded; recall sessions and gallery are not built."),
    ("010", "ok", "检索空间视图", "Retrieval space view",
     "投影仅展示不参与评分（有单测门禁）；换代后 stale 需手动重建；语音仍为 0 点。",
     "Projection is display-only behind a test gate; stale after re-index needs a manual rebuild; voice still has zero points."),
    ("011", "ok", "统一 Agent 入口", "Unified agent entry",
     "任务 137/137；真实网关 A3 回归未跑，SC-005/015/016 未证（gt_v2 仅 5 段）。",
     "137/137 tasks; real-gateway A3 regression not run, SC-005/015/016 unproven (gt_v2 has 5 clips)."),
    ("012", "ok", "视频深度推理", "Video deep reasoning",
     "分段索引 / 摘要 / 负发现 / 三轮控制器有测试；真实长视频与网关评测未跑，dr_v1 为草稿。",
     "Segment index, summaries, negative findings and the 3-round controller are tested; real long-video and gateway evals are not run, dr_v1 is a draft."),
    ("013", "part", "交通流统计", "Traffic-flow statistics",
     "产品链路落地（184s 道口 371/132 实测）；GT 人工标注未做；台账数 = 轨迹数≠精确车辆数。",
     "Product chain shipped (184s crossing: 371/132) ; GT labels outstanding; ledger counts are tracks, not exact vehicles."),
    ("014", "part", "区域闯入监测", "Zone intrusion monitoring",
     "产品链路 + 真实网关回归 3/3；GT 未标、绘制区域 UI 待补、夜间 / 雨雾未验。",
     "Product chain plus real-gateway regression 3/3; GT unlabelled, draw-region UI missing, night / rain unverified."),
    ("015", "plan", "技能包 Studio", "Skill-pack studio",
     "规格完成、未实现；可编辑流程图 + 文本单一语义源仍是设计。",
     "Spec only, not built; editable flow graph + text as one semantic source remains design."),
    ("016", "part", "视频/大图并行分析", "Video / raster superpod",
     "代码 / 契约 / fixture 完成；真实 Maxar 两幅吞吐与找船延迟已测；图像上传→受理→子进程 E2E 已通；目标 GT、1 小时视频、真实浏览器/S3 未验证。",
     "Code / contracts / fixtures done; real throughput and boat-search latency measured on 2 Maxar scenes; image upload→admission→subprocess E2E passes; target GT, 1-hour video and real-browser/S3 remain open."),
]

STATUS_TEXT = {
    "zh": {"ok": "已实现", "part": "部分", "plan": "规划"},
    "en": {"ok": "Shipped", "part": "Partial", "plan": "Planned"},
}

# ------------------------------------------------------------------- copy ----
COPY = {
    "zh": {
        "cover_kicker": "PANOPTES · 四A架构 · 现状标注 · 2026-10-30",
        "cover_title": ("四A架构现状", "已实现 · 部分实现 · 规划"),
        "cover_lead": "依据 AGENTS.md「当前真实状态」与源码核对逐层整理。"
                      "「已实现」只代表有代码与测试 / 实跑证据，不是质量结论；"
                      "完整缺口见各 spec 的 validation 文档。",
        "cover_tally": ("已实现", "部分实现", "规划"),
        "cover_index": "六层速览",
        "cover_legend": "每个小条形为该层的状态构成",
        "cover_footer": "来源：AGENTS.md「当前真实状态」+ 源码核对（2026-10-30）· 目标蓝图见 architecture.html（未标现状）",
        "p1_kicker": "PANOPTES · 四A架构现状 · 2026-10-30",
        "p1_title": "整体架构：从入口到数据治理，逐层标状态",
        "p1_legend": [("ok", "已实现 · 有代码与证据"),
                      ("part", "部分实现 · 有明确缺口"),
                      ("plan", "规划 · 仅蓝图")],
        "p1_sidebar": "状态统计（本页）",
        "p1_tally": ("已实现", "部分实现", "规划"),
        "p1_discipline": "读图纪律",
        "p1_bullets": [
            "「已实现」≠ 质量达标：网关回归、GT 标注、长视频等真实评测多数没跑完，以 validation 文档为准。",
            "「部分实现」的注记就是验收缺口清单，汇报时不得省略。",
            "「规划」项不得对外说成已有能力；旧蓝图已与仓库漂移，以本页 + AGENTS.md 为准。",
        ],
        "p1_files": "配套文件",
        "p1_note": "组件名按 src/panoptes/ 真实命名",
        "p2_title": "Spec 现状对照（001–016）",
        "p2_sub": "以 AGENTS.md 为准；状态只说明落地程度，注记写明未验证的部分。",
        "p2_cols": ("Spec", "状态", "注记（缺口与边界）"),
        "page": "{}",
    },
    "en": {
        "cover_kicker": "PANOPTES · 4A ARCHITECTURE · STATUS · 2026-10-30",
        "cover_title": ("4A Architecture Today", "Shipped · Partial · Planned"),
        "cover_lead": "Compiled layer by layer from AGENTS.md's \u201ccurrent true state\u201d and a source "
                      "review. \u201cShipped\u201d means code plus test or run evidence \u2014 not a quality "
                      "verdict. Each spec's validation doc holds the full gap list.",
        "cover_tally": ("Shipped", "Partial", "Planned"),
        "cover_index": "Six layers at a glance",
        "cover_legend": "Each mini-bar is that layer's status mix",
        "cover_footer": "Source: AGENTS.md \u201ccurrent true state\u201d + source review, 2026-10-30 \u00b7 Target blueprint: architecture.html (no status marks)",
        "p1_kicker": "PANOPTES · 4A ARCHITECTURE STATUS · 2026-10-30",
        "p1_title": "Overall architecture, layer by layer",
        "p1_legend": [("ok", "Shipped · code + evidence"),
                      ("part", "Partial · named gaps"),
                      ("plan", "Planned · blueprint only")],
        "p1_sidebar": "Status tally (this page)",
        "p1_tally": ("Shipped", "Partial", "Planned"),
        "p1_discipline": "Reading discipline",
        "p1_bullets": [
            "Shipped is not quality met: gateway regression, GT labels and long-video evaluation are mostly open \u2014 the validation docs are authoritative.",
            "A partial card's note is the acceptance-gap list; do not drop it when reporting.",
            "Planned items are not capabilities. The old blueprint has drifted from the repo; this page plus AGENTS.md is the reference.",
        ],
        "p1_files": "Related files",
        "p1_note": "Component names follow src/panoptes/",
        "p2_title": "Spec status (001\u2013016)",
        "p2_sub": "AGENTS.md is authoritative; status shows how far it got, the note names what is unverified.",
        "p2_cols": ("Spec", "Status", "Notes (gaps and limits)"),
        "page": "{}",
    },
}

# --------------------------------------------------------------- geometry ----
W, H = 13.333, 7.5
M = 0.42
SB_W = 2.22          # sidebar width on the diagram slide
SB_X = W - M - SB_W
MAIN_W = SB_X - 0.30 - M
LAB_W = 0.94
NODE_GAP = 0.075
NODE_X = M + LAB_W + 0.13
NODE_W = M + MAIN_W - NODE_X


def blank(prs):
    return prs.slides.add_slide(prs.slide_layouts[6])


def page_num(s, n):
    label(s, W - M - 0.9, 7.14, 0.9, 0.18, f"{n} / 3", "en", 6.6, FAINT,
          align=PP_ALIGN.RIGHT)


def tally(nodes):
    c = {"ok": 0, "part": 0, "plan": 0}
    for st, _, _ in nodes:
        c[st] += 1
    return c


# ------------------------------------------------------------------ cover ----
def cover(prs, lang):
    s = blank(prs)
    c = COPY[lang]
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = WHITE

    label(s, 0.95, 1.24, 6.6, 0.2, c["cover_kicker"], lang, 8, FAINT, spc=1.2)

    tf = textbox(s, 0.95, 1.52, 6.3, 1.45)
    put(tf, c["cover_title"][0], lang, 33, INK, bold=True, line=1.06)
    p = tf.add_paragraph()
    p.alignment = PP_ALIGN.LEFT
    p.line_spacing = 1.06
    r = p.add_run()
    r.text = c["cover_title"][1]
    style(r, lang, 21, MUTED, bold=False)

    tf = textbox(s, 0.95, 3.28, 5.55, 1.5)
    put(tf, c["cover_lead"], lang, 10.5, MUTED, line=1.62)

    total = {"ok": 0, "part": 0, "plan": 0}
    for layer in LAYERS:
        for k, v in tally(layer["nodes"]).items():
            total[k] += v
    for i, key in enumerate(("ok", "part", "plan")):
        x = 0.95 + i * 1.62
        label(s, x, 5.22, 1.5, 0.55, str(total[key]), lang, 30, ST_COLOR[key], bold=True)
        label(s, x, 5.84, 1.5, 0.2, c["cover_tally"][i], lang, 8, MUTED)

    hline(s, 0.95, 6.42, 5.55, RULE, 1.0)
    label(s, 0.95, 6.56, 6.0, 0.4, c["cover_footer"], lang, 7, FAINT, line=1.5)

    # right: six layers with their status mix
    x0 = 7.55
    label(s, x0, 1.24, 4.5, 0.2, c["cover_index"], lang, 8, FAINT, spc=1.2)
    bars_w = 1.72
    top = 1.58
    row_h = 0.66
    for i, layer in enumerate(LAYERS):
        y = top + i * (row_h + 0.145)
        col = layer["color"]
        cnt = tally(layer["nodes"])
        n = sum(cnt.values())

        shape(s, MSO_SHAPE.OVAL, x0 + 0.01, y + 0.27, 0.085, 0.085, fill=col)
        label(s, x0 + 0.24, y + 0.22, 1.75, 0.22, layer[lang], lang, 10.5, INK)

        bx = x0 + 2.02
        x = bx
        for key in ("ok", "part", "plan"):
            seg = bars_w * cnt[key] / n
            if seg <= 0:
                continue
            if key == "plan":
                shape(s, MSO_SHAPE.ROUNDED_RECTANGLE, x, y + 0.295, seg, 0.055,
                      fill=mix(PLAN, WHITE, 0.72), radius=0.03)
            else:
                shape(s, MSO_SHAPE.ROUNDED_RECTANGLE, x, y + 0.295, seg, 0.055,
                      fill=ST_COLOR[key], radius=0.03)
            x += seg + 0.02
        txt = " · ".join(str(cnt[k]) for k in ("ok", "part", "plan"))
        label(s, x0 + 3.94, y + 0.22, 0.9, 0.22, txt, lang, 8, FAINT,
              align=PP_ALIGN.RIGHT)

    label(s, x0, 6.56, 4.4, 0.2, c["cover_legend"], lang, 7, FAINT)
    page_num(s, 1)
    return s


# ------------------------------------------------------- diagram (slide 2) ----
def dot(s_, x, y, st, size=0.052):
    """Status dot as a real shape — glyph dots change size with font fallback."""
    if st == "plan":
        return shape(s_, MSO_SHAPE.OVAL, x, y, size * 0.9, size * 0.9,
                     fill=None, line_color=PLAN, line_w=0.9)
    return shape(s_, MSO_SHAPE.OVAL, x, y, size, size, fill=ST_COLOR[st])


def badge(s, x, y, w, h, st, lang):
    dot(s, x, y + 0.055, st)
    label(s, x + 0.083, y, w - 0.083, h, STATUS_TEXT[lang][st], lang, 6.6,
          ST_COLOR[st], line=1.0)


def node_card(s, x, y, w, h, node, layer, lang):
    st, zh, en = node
    title, desc = zh if lang == "zh" else en
    col = layer["color"]
    planned = st == "plan"
    shape(
        s, MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h,
        fill=PAPER if planned else mix(col, WHITE, 0.945),
        line_color=mix(col, WHITE, 0.84),
        line_w=0.6, radius=0.055, dash=planned,
    )

    tf = textbox(s, x + 0.085, y + 0.062, w - 0.17, h - 0.20)
    lines = title.split("\n")
    put(tf, lines[0], lang, 8.3, INK if not planned else INK, bold=True, line=1.0)
    for extra in lines[1:]:
        p = tf.add_paragraph()
        p.alignment = PP_ALIGN.LEFT
        p.line_spacing = 1.0
        r = p.add_run()
        r.text = extra
        style(r, lang, 8.3, INK, bold=True)
    p = tf.add_paragraph()
    p.alignment = PP_ALIGN.LEFT
    p.line_spacing = 1.16
    p.space_before = Pt(1.6)
    r = p.add_run()
    r.text = desc
    style(r, lang, 7.0, MUTED)

    badge(s, x + 0.085, y + h - 0.185, w - 0.17, 0.15, st, lang)


def diagram(prs, lang):
    s = blank(prs)
    c = COPY[lang]
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = WHITE

    label(s, M, 0.30, 6.0, 0.18, c["p1_kicker"], lang, 7.2, FAINT, spc=1.1)

    # legend, top-right
    items = c["p1_legend"]
    ws = [0.075 + text_width(t, 7.2) + 0.22 for _, t in items]
    lx = W - M - (sum(ws) + 0.14 * (len(ws) - 1))
    for (st, txt), wd in zip(items, ws, strict=False):
        dot(s, lx, 0.322, st, 0.05)
        label(s, lx + 0.075, 0.29, wd - 0.075, 0.18, txt, lang, 7.2, ST_COLOR[st])
        lx += wd + 0.14

    label(s, M, 0.50, MAIN_W, 0.4, c["p1_title"], lang, 21, INK, bold=True)
    hline(s, M, 0.92, W - 2 * M, RULE, 1.0)

    heights = [0.86, 1.06, 0.86, 0.86, 0.78, 0.78]
    gap = 0.166
    y = 0.98
    for layer, h in zip(LAYERS, heights, strict=False):
        col = layer["color"]

        # layer label
        label(s, M, y, LAB_W, h, layer[lang], lang, 9.2, col, bold=True,
              line=1.25, anchor=MSO_ANCHOR.MIDDLE)

        nodes = layer["nodes"]
        if layer["kind"] == "flow":
            arrow_w = 0.19
            cw = (NODE_W - arrow_w * (len(nodes) - 1)) / len(nodes)
            cx = NODE_X
            for i, node in enumerate(nodes):
                node_card(s, cx, y, cw, 0.72, node, layer, lang)
                cx += cw
                if i < len(nodes) - 1:
                    label(s, cx, y, arrow_w, 0.72, "→", lang, 8, FAINT,
                          align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
                    cx += arrow_w
            # chips
            cy = y + 0.72 + 0.085
            items = layer["chips"]
            inner = []
            for st, zh, en in items:
                head, tail = zh if lang == "zh" else en
                inner.append((st, head, tail))
            widths = []
            for _st, head, tail in inner:
                t = head + "  " + tail
                widths.append(text_width(t, 6.9) + 0.34)
            spare = NODE_W - sum(widths) - 0.075 * (len(widths) - 1)
            widths = [wd + spare / len(widths) for wd in widths]
            cx = NODE_X
            for (st, head, tail), wd in zip(inner, widths, strict=False):
                shape(s, MSO_SHAPE.ROUNDED_RECTANGLE, cx, cy, wd, 0.235,
                      fill=mix(layer["color"], WHITE, 0.955),
                      line_color=mix(layer["color"], WHITE, 0.86),
                      line_w=0.6, radius=0.11)
                tf = textbox(s, cx + 0.185, cy, wd - 0.27, 0.235,
                             anchor=MSO_ANCHOR.MIDDLE)
                dot(s, cx + 0.10, cy + 0.094, st, 0.048)
                put(tf, [(head + "  ", {"bold": True}), (tail, {"color": MUTED})],
                    lang, 6.9, INK, line=1.0)
                cx += wd + 0.075
        else:
            n = len(nodes)
            cw = (NODE_W - NODE_GAP * (n - 1)) / n
            cx = NODE_X
            for node in nodes:
                node_card(s, cx, y, cw, h, node, layer, lang)
                cx += cw + NODE_GAP

        y += h + gap

    # flow chevrons in the gaps
    cy = 0.98
    for h in heights[:-1]:
        mid = cy + h + gap / 2
        shape(s, MSO_SHAPE.ISOSCELES_TRIANGLE, NODE_X + NODE_W / 2 - 0.05,
              mid - 0.032, 0.10, 0.064, fill=RULE)
        cy += h + gap

    # sidebar
    sx = SB_X
    label(s, sx, 0.98, SB_W, 0.2, c["p1_sidebar"], lang, 8, FAINT, spc=0.9)
    total = {"ok": 0, "part": 0, "plan": 0}
    for layer in LAYERS:
        for k, v in tally(layer["nodes"]).items():
            total[k] += v
    for i, key in enumerate(("ok", "part", "plan")):
        yy = 1.24 + i * 0.60
        label(s, sx, yy, 0.55, 0.4, str(total[key]), lang, 19, ST_COLOR[key], bold=True)
        label(s, sx + 0.62, yy + 0.10, SB_W - 0.62, 0.22, c["p1_tally"][i],
              lang, 7.8, MUTED)

    label(s, sx, 3.20, SB_W, 0.2, c["p1_discipline"], lang, 8, FAINT, spc=0.9)
    tf = textbox(s, sx, 3.44, SB_W, 2.3)
    for i, bullet in enumerate(c["p1_bullets"]):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = PP_ALIGN.LEFT
        p.line_spacing = 1.42
        p.space_before = Pt(0 if i == 0 else 6)
        r = p.add_run()
        r.text = "· "
        style(r, lang, 7.0, FAINT)
        r = p.add_run()
        r.text = bullet
        style(r, lang, 7.0, MUTED)

    fy = 6.10
    label(s, sx, fy, SB_W, 0.2, c["p1_files"], lang, 8, FAINT, spc=0.9)
    label(s, sx, fy + 0.22, SB_W, 0.72,
          "architecture.md\narchitecture.html · structure.md", lang, 6.8, MUTED,
          line=1.5)

    label(s, M, 7.14, 5.0, 0.18, c["p1_note"], lang, 6.6, FAINT)
    page_num(s, 2)
    return s


# ------------------------------------------------------------- spec table ----
def spec_table(prs, lang):
    s = blank(prs)
    c = COPY[lang]
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = WHITE

    label(s, M, 0.30, 6.0, 0.18, c["p1_kicker"], lang, 7.2, FAINT, spc=1.1)
    label(s, M, 0.50, 8.0, 0.4, c["p2_title"], lang, 21, INK, bold=True)
    label(s, M, 0.90, 9.8, 0.22, c["p2_sub"], lang, 8.4, MUTED)
    page_num(s, 3)

    x_spec, x_stat, x_note = M + 0.12, M + 2.30, M + 3.55
    w_note = W - M - 0.06 - x_note

    y = 1.26
    for txt, xx in zip(c["p2_cols"], (x_spec, x_stat, x_note), strict=False):
        label(s, xx, y, 1.6, 0.18, txt, lang, 7, FAINT, spc=0.8)
    hline(s, M, 1.50, W - 2 * M, BORDER, 0.9)

    y0 = 1.54
    row_h = min(0.39, (7.04 - y0) / len(SPECS))
    for i, (num, st, zh_name, en_name, zh_note, en_note) in enumerate(SPECS):
        yy = y0 + i * row_h
        if i % 2 == 0:
            shape(s, MSO_SHAPE.RECTANGLE, M, yy, W - 2 * M, row_h, fill=PAPER)

        name = zh_name if lang == "zh" else en_name
        note = zh_note if lang == "zh" else en_note
        label(s, x_spec, yy, 0.42, row_h, num, lang, 7.6, FAINT,
              anchor=MSO_ANCHOR.MIDDLE)
        label(s, x_spec + 0.44, yy, 1.66, row_h, name, lang, 8.3, INK,
              bold=True, anchor=MSO_ANCHOR.MIDDLE)

        col = ST_COLOR[st]
        pill_w = max(0.62, text_width(STATUS_TEXT[lang][st], 6.6) + 0.30)
        shape(s, MSO_SHAPE.ROUNDED_RECTANGLE, x_stat, yy + row_h / 2 - 0.105,
              pill_w, 0.21, fill=mix(col, WHITE, 0.90),
              line_color=mix(col, WHITE, 0.68), line_w=0.6, radius=0.105)
        tf = textbox(s, x_stat, yy + row_h / 2 - 0.105, pill_w, 0.21,
                     anchor=MSO_ANCHOR.MIDDLE)
        put(tf, STATUS_TEXT[lang][st], lang, 6.6, col, align=PP_ALIGN.CENTER)

        label(s, x_note, yy, w_note, row_h, note, lang, 7.6, MUTED,
              anchor=MSO_ANCHOR.MIDDLE, line=1.2)
    return s


# ------------------------------------------------------------------ build ----
def build(lang: str, path: str):
    prs = Presentation()
    prs.slide_width = Inches(W)
    prs.slide_height = Inches(H)
    cover(prs, lang)
    diagram(prs, lang)
    spec_table(prs, lang)
    prs.core_properties.title = "Video Arts 4A architecture status"
    prs.core_properties.author = "Video Arts"
    prs.save(path)
    return path


if __name__ == "__main__":
    for lang in ("zh", "en"):
        out = os.path.abspath(os.path.join(OUT, f"architecture-4a-{lang}.pptx"))
        build(lang, out)
        print("wrote", out)

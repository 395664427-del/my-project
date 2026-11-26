# -*- coding: utf-8 -*-
"""生成直白版《openjiuwen 缺陷清单与改进建议》Word：缺陷列表 + 我们的修复 + 改进建议 + archify 图。"""
import json
from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

BASE = "deliverables/openjiuwen-diagrams-2026-11-23"
DEFECTS = json.load(open(BASE + "/defects.json", encoding="utf-8"))
EAST, LATIN = "PingFang SC", "Calibri"
INK = RGBColor(0x1F, 0x2A, 0x37)
BLUE = RGBColor(0x1D, 0x4E, 0xD8)
RED = RGBColor(0xC0, 0x26, 0x26)
ORANGE = RGBColor(0xB4, 0x53, 0x09)
GRAY = RGBColor(0x6B, 0x72, 0x80)
SEVC = {"P0": RED, "P1": ORANGE, "P2": BLUE}

doc = Document()
for sec in doc.sections:
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
    sec.top_margin = sec.bottom_margin = Cm(2.0)
    sec.left_margin = sec.right_margin = Cm(2.2)


def style_font(style, size=10.5, bold=False, color=INK):
    style.font.name = LATIN
    style.font.size = Pt(size)
    style.font.bold = bold
    style.font.color.rgb = color
    rpr = style.element.get_or_add_rPr()
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts"); rpr.append(rf)
    rf.set(qn("w:eastAsia"), EAST)


style_font(doc.styles["Normal"], 10.5)
doc.styles["Normal"].paragraph_format.line_spacing = 1.3
doc.styles["Normal"].paragraph_format.space_after = Pt(5)
for name, size, color in (("Heading 1", 15, BLUE), ("Heading 2", 12, INK)):
    st = doc.styles[name]
    style_font(st, size, True, color)
    st.paragraph_format.space_before = Pt(12)
    st.paragraph_format.space_after = Pt(5)


def rf(r, size=10.5, bold=False, color=INK):
    r.font.name = LATIN
    r.font.size = Pt(size)
    r.font.bold = bold
    r.font.color.rgb = color
    rpr = r._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts"); rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), EAST)
    return r


def para(text="", size=10.5, bold=False, color=INK, align=None, after=5):
    p = doc.add_paragraph()
    if align is not None:
        p.alignment = align
    p.paragraph_format.space_after = Pt(after)
    if text:
        rf(p.add_run(text), size, bold, color)
    return p


def label_para(label, text, color=BLUE, size=10.5):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(4)
    rf(p.add_run(label), size, True, color)
    rf(p.add_run(text), size)
    return p


def shade(cell, fill):
    tcpr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear"); shd.set(qn("w:fill"), fill)
    tcpr.append(shd)


def cell_text(cell, text, bold=False, color=INK, size=9):
    cell.text = ""
    p = cell.paragraphs[0]
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.space_before = Pt(2)
    rf(p.add_run(text), size, bold, color)


def make_table(headers, rows, widths, fills=None):
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(headers):
        cell_text(t.rows[0].cells[i], h, True, RGBColor(0xFF, 0xFF, 0xFF), 9)
        shade(t.rows[0].cells[i], "1D4ED8")
    for ri, row in enumerate(rows):
        cells = t.add_row().cells
        for ci, val in enumerate(row):
            col = SEVC.get(val, INK) if ci == 1 else INK
            cell_text(cells[ci], val, ci == 1, col, 9)
            if ri % 2 == 1:
                shade(cells[ci], "F3F6FC")
    for ci, w in enumerate(widths):
        for row in t.rows:
            row.cells[ci].width = Cm(w)
    return t


# 页脚
fp = doc.sections[0].footer.paragraphs[0]
fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
rf(fp.add_run("openjiuwen 缺陷清单与改进建议 · 第 "), 9, False, GRAY)
r = fp.add_run(); rf(r, 9, False, GRAY)
f1 = OxmlElement("w:fldChar"); f1.set(qn("w:fldCharType"), "begin")
it = OxmlElement("w:instrText"); it.text = "PAGE"
f2 = OxmlElement("w:fldChar"); f2.set(qn("w:fldCharType"), "end")
r._element.append(f1); r._element.append(it); r._element.append(f2)
rf(fp.add_run(" 页"), 9, False, GRAY)

# ===== 标题与开场 =====
para("openjiuwen 缺陷清单与改进建议", 20, True, BLUE, WD_ALIGN_PARAGRAPH.CENTER, 4)
para("基于 openjiuwen 0.1.11 · 2026-11-23 · 视频分析平台开发过程发现", 10, False, GRAY,
     WD_ALIGN_PARAGRAPH.CENTER, 12)
para("在开发过程中，我们发现 openjiuwen 有如下缺陷：共 16 项，其中 7 项致命（P0）、6 项高风险（P1）、"
     "3 项工效学（P2）。每一项都已在平台侧做了 workaround（见各条「我们的修复」），但截至本文，"
     "没有任何一项向 openjiuwen 上游正式上报。以下先给总表，再逐条列出：缺陷 → 我们的修复 → "
     "建议 openjiuwen 如何改进；文末附缺陷定位架构图、分布图与时间线。", 10.5)

# ===== 一、总表 =====
doc.add_heading("一、缺陷总表", level=1)
rows = [[d["id"], d["sev"], d["title"], d["where"],
         {"S1": "harness/runtime.py:635-654", "S2": "工具注解改 dict/list（c22c7db）",
          "S3": "session/runtime.py:1541-1593", "S4": "harness/runtime.py:420-421",
          "S5": "harness/runtime.py:55-65", "S6": "general_tools.py 自研抓取",
          "S7": "harness/policy.py:137-142", "S8": "harness/runtime.py:348-382",
          "S9": "harness/runtime.py:384-395", "S10": "自研 VisualWorkingMemory",
          "S11": "harness/runtime.py:554-558", "S12": "session/runtime.py:1519-1538",
          "S13": "HarnessBudget + LoopThread", "S14": "harness/runtime.py:444-449",
          "S15": "harness/runtime.py:68-110", "S16": "规避该注解形态"}[d["id"]]]
        for d in DEFECTS]
make_table(["编号", "严重度", "缺陷", "SDK 位置（0.1.11）", "我们的修复位置"],
           rows, [1.1, 1.3, 5.5, 4.7, 4.0])

# ===== 二、逐条 =====
doc.add_heading("二、逐条明细：缺陷 / 我们的修复 / 改进建议", level=1)
for d in DEFECTS:
    h = doc.add_heading(level=2)
    rf(h.add_run(f"{d['id']}（{d['sev']}）{d['title']}"), 12, True, SEVC[d["sev"]])
    label_para("【缺陷】", d["defect"])
    if d.get("impact"):
        label_para("【实际影响】", d["impact"], color=GRAY)
    label_para("【我们的修复】", d["fix"], color=RGBColor(0x15, 0x80, 0x3D))
    label_para("【建议 openjiuwen 改进】", d["suggest"])

# ===== 三、图 =====
doc.add_heading("三、缺陷定位架构图与分布图（archify）", level=1)
para("三张图均为自包含交互 HTML（点击节点聚焦、#focus=<id> 追溯关联），此处嵌入静态版；"
     "交互版与 Typed JSON IR 在同目录 openjiuwen-diagrams-2026-11-23/ 下。", 10, False, GRAY)
figs = [
    ("openjiuwen-bug-architecture.png", "图 1　缺陷定位架构图",
     "四层：我们的平台 → 我们的补丁层（12 个 workaround，绿）→ openjiuwen SDK（缺陷位置，粉框=P0/黄框=P1/蓝框=P2）→ 外部。"
     "红色虚线为 S6 的 URL 外发通道，黄色虚线为 S5 的默认落盘通道。交互版：openjiuwen-bug-architecture.html"),
    ("openjiuwen-bug-distribution.png", "图 2　缺陷分布树（严重度 → SDK 模块 → 缺陷）",
     "P0×7 / P1×6 / P2×3；模块分布：主循环与结果契约 3、Schema 生成与校验 3、工具执行 2、工具接口/Runner 2、"
     "资源管理/日志/Web 工具/模型客户端/上下文/会话存储各 1。交互版：openjiuwen-bug-distribution.html"),
    ("openjiuwen-bug-timeline.png", "图 3　发现与修复时间线（2026-10-20 → 11-23）",
     "泳道=严重度。10-20/21 002 接入期 → 10-27 011 定型 → 11-17 T182/T183 → 11-19~21 049-053 → "
     "11-23 本次审计新发现（S6 jina 外发/no_proxy typo、S9 重试语义、S10、S11、S16）。交互版：openjiuwen-bug-timeline.html"),
]
for fname, cap, note in figs:
    doc.add_picture(BASE + "/" + fname, width=Cm(16.6))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    para(cap, 10.5, True, INK, WD_ALIGN_PARAGRAPH.CENTER, 2)
    para(note, 9.5, False, GRAY, after=10)

# ===== 四、建议 =====
doc.add_heading("四、上报与后续建议", level=1)
label_para("1. 向上游正式上报。",
           "渠道为 SDK 包元数据声明的官方仓库 gitcode.com/openJiuwen/agent-core 的 Issue 区。"
           "按 S1→S2→S3→S6→S5→S7→S4 顺序提 7 个 P0；S6 拆成 3 个独立 issue（SSRF / jina 外发 / no_proxy typo），"
           "安全类走私有披露优先。每条附版本、最小复现、生产影响、期望行为。")
label_para("2. 给补丁装报警器。",
           "把每个 workaround 对应的 SDK 行为写成契约测试（Any schema 带 type、触顶 result_type 可识别、"
           "同步工具不阻塞循环、重复 card id 行为、默认日志配置、fetch SSRF）。SDK 升级即跑，行为变化立刻报警。")
label_para("3. 升级逐项复核。",
           "0.1.12+ 发布时按 11 项清单核对（见技术版文档 §5.3）；确认修复才撤对应补丁，一次撤一项并真实重跑验证。")
label_para("4. 建立缺陷台账。",
           "今后每加一个 workaround 必须登记：缺陷/根因行号/复现/上报链接/状态。不允许致命问题只活在代码注释里。")
label_para("5. 归因纪律。",
           "成本串账、trace 限值、覆盖快照膨胀、交付占位、折叠失忆、单模型自审等 10 项是我们自己的实现/配置问题"
           "（已修），不向上游报，避免误报稀释焦点。清单见技术版文档 §4。")

para("证据来源：平台真实运行记录（var/platform.db 041 trace）、修复提交历史（c22c7db / d96b608 / f5c1bc1 / "
     "70cecf2 等）、openjiuwen 0.1.11 源码逐行核对、本机最小复现。技术版（含行号、复现脚本、issue 模板、"
     "升级清单）：docs/diagnostics/openjiuwen-sdk-issues-and-recommendations-2026-11-23.md。", 9.5, False, GRAY)

doc.core_properties.title = "openjiuwen 缺陷清单与改进建议"
doc.core_properties.author = "AIVideoPlatform 团队"
OUT = "deliverables/openJiuwen缺陷清单与改进建议-2026-11-23.docx"
doc.save(OUT)
print("saved:", OUT)
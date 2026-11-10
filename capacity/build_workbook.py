# -*- coding: utf-8 -*-
"""生成《OpenLab 50 并发资源评估与申请》Excel（XlsxWriter）。"""
from __future__ import annotations

import math
import os
from datetime import date

import xlsxwriter

from capacity.model import build

M = build()
OUT = "deliverables/OpenLab_50并发资源评估与申请_v1.1_20261110.xlsx"

INK = "#10243E"
INK2 = "#1D3A5C"
ACCENT = "#E84026"
ACCENT_DARK = "#B92E18"
GOLD = "#C9922B"
TEAL = "#176B73"
LIGHT = "#F4F7FB"
LIGHT2 = "#E8EFF7"
BORDER = "#CBD6E2"
GRAY = "#5B6B7C"
GREEN = "#2E7D5B"
WHITE = "#FFFFFF"

FONT = "Microsoft YaHei"


def money(v) -> str:
    return f"¥{v:,.0f}"


def wan(v) -> str:
    return f"{v/10000:,.1f} 万"


class Book:
    def __init__(self):
        self.wb = xlsxwriter.Workbook(OUT, {"nan_inf_to_errors": True})
        self.wb.set_properties({
            "title": "OpenLab 50 并发资源评估与申请",
            "subject": "视频智能分析平台容量评估",
            "author": "平台架构组",
            "company": "九问百目",
            "comments": "依据仓库实测锚点 + 厂商公开规格 + 明示假设；价格与配额需采购/商务确认。",
        })
        self.f = {}
        self._formats()

    def fmt(self, name, **kw):
        if name not in self.f:
            base = {"font_name": FONT, "font_size": 10, "font_color": INK, "valign": "vcenter"}
            base.update(kw)
            self.f[name] = self.wb.add_format(base)
        return self.f[name]

    def _formats(self):
        self.fmt("band", bold=True, font_size=26, font_color=WHITE, bg_color=INK,
                 align="left", valign="vcenter", indent=1)
        self.fmt("band_sub", font_size=10, font_color="#C9D6E6", bg_color=INK,
                 align="left", valign="vcenter", indent=1)
        self.fmt("accent_line", bg_color=ACCENT)
        self.fmt("h1", bold=True, font_size=15, font_color=INK)
        self.fmt("h2", bold=True, font_size=11, font_color=INK)
        self.fmt("h2_accent", bold=True, font_size=11, font_color=ACCENT)
        self.fmt("body", font_size=10, font_color=INK, text_wrap=True, valign="top")
        self.fmt("body_b", bold=True, font_size=10, font_color=INK, text_wrap=True, valign="top")
        self.fmt("small", font_size=9, font_color=GRAY, text_wrap=True, valign="top")
        self.fmt("small_c", font_size=9, font_color=GRAY, align="center", text_wrap=True)
        self.fmt("th", bold=True, font_size=9.5, font_color=WHITE, bg_color=INK,
                 align="center", valign="vcenter", text_wrap=True, border=1, border_color=INK)
        self.fmt("th2", bold=True, font_size=9.5, font_color=WHITE, bg_color=TEAL,
                 align="center", valign="vcenter", text_wrap=True, border=1, border_color=TEAL)
        self.fmt("td", font_size=9.5, font_color=INK, text_wrap=True, valign="top",
                 border=1, border_color=BORDER)
        self.fmt("td_alt", font_size=9.5, font_color=INK, text_wrap=True, valign="top",
                 border=1, border_color=BORDER, bg_color=LIGHT)
        self.fmt("td_c", font_size=9.5, font_color=INK, align="center", valign="vcenter",
                 text_wrap=True, border=1, border_color=BORDER)
        self.fmt("td_c_alt", font_size=9.5, font_color=INK, align="center", valign="vcenter",
                 text_wrap=True, border=1, border_color=BORDER, bg_color=LIGHT)
        self.fmt("td_indent", font_size=9.5, font_color=INK, text_wrap=True, valign="top",
                 border=1, border_color=BORDER, indent=1)
        self.fmt("td_num", font_size=9.5, font_color=INK, align="right", valign="vcenter",
                 border=1, border_color=BORDER, num_format="#,##0")
        self.fmt("td_num_alt", font_size=9.5, font_color=INK, align="right", valign="vcenter",
                 border=1, border_color=BORDER, bg_color=LIGHT, num_format="#,##0")
        self.fmt("td_dec", font_size=9.5, font_color=INK, align="right", valign="vcenter",
                 border=1, border_color=BORDER, num_format="#,##0.0")
        self.fmt("td_pct", font_size=9.5, font_color=INK, align="right", valign="vcenter",
                 border=1, border_color=BORDER, num_format="0.0%")
        self.fmt("td_money", font_size=9.5, font_color=INK, align="right", valign="vcenter",
                 border=1, border_color=BORDER, num_format="¥#,##0")
        self.fmt("total_td", bold=True, font_size=10, font_color=WHITE, bg_color=INK2,
                 border=1, border_color=INK2, align="right", valign="vcenter", num_format="#,##0")
        self.fmt("total_td_l", bold=True, font_size=10, font_color=WHITE, bg_color=INK2,
                 border=1, border_color=INK2, align="left", valign="vcenter")
        self.fmt("total_money", bold=True, font_size=10, font_color=WHITE, bg_color=ACCENT_DARK,
                 border=1, border_color=ACCENT_DARK, align="right", valign="vcenter", num_format="¥#,##0")
        self.fmt("kpi_num", bold=True, font_size=26, font_color=ACCENT, bg_color=LIGHT2,
                 align="center", valign="vcenter", border=1, border_color=BORDER)
        self.fmt("kpi_label", font_size=9, font_color=GRAY, bg_color=LIGHT2,
                 align="center", valign="vcenter", border=1, border_color=BORDER)
        self.fmt("kpi_unit", bold=True, font_size=11, font_color=ACCENT, bg_color=LIGHT2,
                 align="center", valign="vcenter")
        self.fmt("box", font_size=10, font_color=INK, bg_color=LIGHT, text_wrap=True,
                 valign="top", border=1, border_color=BORDER, indent=1)
        self.fmt("box_title", bold=True, font_size=11, font_color=WHITE, bg_color=ACCENT,
                 align="left", valign="vcenter", indent=1)
        self.fmt("note", font_size=9, font_color=GRAY, text_wrap=True, valign="top")
        self.fmt("good", bold=True, font_size=10, font_color=GREEN, text_wrap=True, valign="top")
        self.fmt("warn", bold=True, font_size=10, font_color=ACCENT, text_wrap=True, valign="top")
        self.fmt("link", font_size=8.5, font_color="#1F5FA8", underline=1, text_wrap=True, valign="top")

    # ---------- helpers ----------
    def setup(self, ws, title, subtitle, cols=10, widths=None):
        ws.set_tab_color(ACCENT)
        ws.hide_gridlines(2)
        ws.set_landscape()
        ws.set_paper(9)
        ws.set_margins(0.3, 0.3, 0.45, 0.7)
        ws.fit_to_pages(1, 0)
        ws.repeat_rows(0, 2)
        ws.set_footer("&L九问百目 · OpenLab 50 并发资源评估&C内部资料&R第 &P / &N 页")
        ws.merge_range(0, 0, 0, cols - 1, title, self.f["band"])
        ws.set_row(0, 32)
        ws.merge_range(1, 0, 1, cols - 1, subtitle, self.f["band_sub"])
        ws.set_row(1, 20)
        ws.merge_range(2, 0, 2, cols - 1, "", self.f["accent_line"])
        ws.set_row(2, 3)
        if widths:
            for i, w in enumerate(widths):
                ws.set_column(i, i, w)

    def hdr(self, ws, r, cols, fmt="th"):
        for i, h in enumerate(cols):
            ws.write(r, i, h, self.f[fmt])
        ws.set_row(r, 30)

    def row(self, ws, r, vals, widths, zebra=False, fmts=None, min_h=18, max_h=96):
        lines = 1
        for v, w in zip(vals, widths):
            if v is None:
                continue
            s = str(v)
            units = sum(2 if ord(ch) > 127 else 1 for ch in s)
            lines = max(lines, math.ceil(units / max(w * 0.92, 4)))
        ws.set_row(r, min(max_h, max(min_h, 15 + 11 * (lines - 1))))
        for i, v in enumerate(vals):
            f = self.f[fmts[i]] if fmts else self.f["td_alt" if zebra else "td"]
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                ws.write_number(r, i, v, f)
            else:
                ws.write(r, i, "" if v is None else str(v), f)

    def box(self, ws, r1, c1, r2, c2, title, text, widths_total):
        ws.merge_range(r1, c1, r1, c2, title, self.f["box_title"])
        ws.merge_range(r1 + 1, c1, r2, c2, text, self.f["box"])
        # 行高按文本估算
        units = sum(2 if ord(ch) > 127 else 1 for ch in text)
        lines = max(1, math.ceil(units / max(widths_total * 1.0, 10)))
        per = max(18, 14 + 11 * (lines - 1))
        for rr in range(r1 + 1, r2 + 1):
            ws.set_row(rr, max(20, min(34, per)))

    def chart_style(self, chart, title, width=760, height=330):
        chart.set_title({"name": title, "name_font": {"name": FONT, "size": 12, "bold": True, "color": INK}})
        chart.set_size({"width": width, "height": height})
        chart.set_chartarea({"border": {"none": True}, "fill": {"color": WHITE}})
        chart.set_plotarea({"border": {"none": True}, "fill": {"color": WHITE}})
        chart.set_legend({"position": "bottom", "font": {"name": FONT, "size": 9, "color": GRAY}})
        chart.set_x_axis({"num_font": {"name": FONT, "size": 8, "color": GRAY},
                          "line": {"color": BORDER}, "major_gridlines": {"visible": False}})
        chart.set_y_axis({"num_font": {"name": FONT, "size": 8, "color": GRAY},
                          "line": {"none": True}, "major_gridlines": {"visible": True, "line": {"color": "#EDF1F6"}}})
        return chart


def sheet_cover(b: Book):
    ws = b.wb.add_worksheet("00_封面")
    ws.set_tab_color(INK)
    ws.hide_gridlines(2)
    ws.set_landscape()
    ws.set_paper(9)
    ws.set_margins(0.25, 0.25, 0.3, 0.3)
    ws.fit_to_pages(1, 1)
    for i, w in enumerate([2, 20, 20, 20, 20, 20, 20, 20, 20, 2]):
        ws.set_column(i, i, w)

    for rr in range(0, 8):
        for cc in range(0, 10):
            ws.write_blank(rr, cc, None, b.f["band"])
        ws.set_row(rr, 26)
    ws.merge_range(1, 1, 1, 8, "视频智能分析平台", b.f["band"])
    ws.merge_range(2, 1, 2, 8, "50 并发部署资源评估与申请", b.f["band"])
    ws.merge_range(4, 1, 4, 8,
                   "OpenLab · 2026 年 11 月　|　双 LLM 路线：华为云 MaaS / 本地昇腾 910B　|　CV 路线：Atlas 300I Duo / 纯 CPU",
                   b.f["band_sub"])
    ws.merge_range(6, 1, 6, 8, "严谨评估 · 可追溯 · 明示余量 · 价格与配额待商务确认", b.f["band_sub"])
    ws.merge_range(8, 0, 8, 9, "", b.f["accent_line"])
    ws.set_row(8, 4)

    # KPI tiles
    tiles = [
        ("50", "在线并发会话", "人"),
        ("12", "同时分析任务", "个"),
        ("7,000", "LLM 峰值输入", "tok/s"),
        ("16", "热存储申请", "TB"),
    ]
    starts = [1, 3, 5, 7]
    for (num, label, unit), c in zip(tiles, starts):
        ws.merge_range(11, c, 13, c + 1, num, b.f["kpi_num"])
        ws.merge_range(14, c, 14, c + 1, f"{label}（{unit}）", b.f["kpi_label"])
        for rr in (11, 12, 13):
            ws.set_row(rr, 26)
    ws.set_row(14, 20)

    # 结论先行
    ws.merge_range(16, 1, 16, 8, "结论先行", b.f["box_title"])
    ws.set_row(16, 24)
    text = (
        "① 50 并发按“50 在线会话 / 12 个同时分析任务 / 40 个并发 LLM 请求”定义，不是 50 路实时视频；"
        "基础资源为 140 vCPU、592 GB 内存、3×Atlas 300I Duo、16 TB 热存储。\n"
        "② LLM 建议优先华为云 MaaS：3 年 TCO 约 120 万元；本地 4×Atlas 800I A2（32 卡）约 613 万元，"
        "云端约为本地的 1/5。本地部署只应由“数据不出域 / 离线”驱动，而不是成本。\n"
        "③ CV 卡方案与纯 CPU 方案硬件 BOM 基本持平（约 70 万元；新购另需约 15 万适配费）；300I Duo 对统计/监测类任务收益最大"
        "（CPU 降 50–65%），交通深析约降 10%，换来的主要是时延与 CPU 余量。"
    )
    ws.merge_range(17, 1, 22, 8, text, b.f["box"])
    for rr in range(17, 23):
        ws.set_row(rr, 24)

    # meta
    meta = [
        ("版本", "V1.1（评审稿）"),
        ("日期", "2026-11-10"),
        ("编制", "平台架构组"),
        ("依据", "仓库真实运行产物 + DeepSeek/华为公开资料 + 明示假设（详见 12_来源证据）"),
        ("密级", "内部资料 · 对外需脱敏"),
    ]
    r = 24
    for k, v in meta:
        ws.write(r, 1, k, b.f["body_b"])
        ws.merge_range(r, 2, r, 8, v, b.f["body"])
        ws.set_row(r, 20)
        r += 1

    ws.merge_range(30, 1, 30, 8,
                   "提示：本表所有“估算/待实测”数字均带证据等级；采购前请用厂商报价、现场 Benchmark 替换。",
                   b.f["small"])
    return ws


def sheet_summary(b: Book):
    ws = b.wb.add_worksheet("01_结论摘要")
    widths = [24, 34, 34, 17, 25]
    b.setup(ws, "01 · 结论摘要", "两个方案、四条路线：先把结论说清楚，再给测算过程。", 5, widths)

    b.box(ws, 4, 0, 7, 4, "一句话结论",
          "推荐方案 A（华为云 MaaS + 300I Duo）：满足 50 并发，3 年 TCO 约 120 万元，交付 4–6 周；"
          "若数据必须不出域，选方案 B（本地 4×Atlas 800I A2），但预算约 613 万元，且必须先做 552B 模型 POC。",
          130)
    for rr in range(5, 8):
        ws.set_row(rr, 18)

    r = 9
    b.hdr(ws, r, ["维度", "方案 A：华为云 LLM + 300I Duo", "方案 B：本地 LLM + 300I Duo", "CPU 变体", "备注"])
    rows = [
        ("计算节点（vCPU / 内存）", "140 vCPU / 592 GB", "140 vCPU / 592 GB", "172 vCPU / 720 GB", "含 API、Worker、DB、存储、管理"),
        ("AI 加速", "3×Atlas 300I Duo（96 GB）", "3×300I Duo + 32×Ascend 910B", "0（纯 CPU）", "910B 为 4 台 Atlas 800I A2"),
        ("LLM 资源", "MaaS API：600k TPM / 40 并发", "32 卡，2 副本；prefill 8,000 tok/s", "同方案 A", "本地吞吐为估算，需 POC"),
        ("存储", "16 TB 热 + 16 TB 冷", "16 TB 热 + 16 TB 冷", "16 TB 热 + 16 TB 冷", "90 天热保留 + 1 年归档"),
        ("Capex（含 10% 预备费）", "69.7 万元", "423.9 万元", "69.0 万元", "不含机房土建"),
        ("月度 Opex（含云 token）", "1.38 万元", "5.26 万元", "1.42 万元", "电费 + 维保 + 云费"),
        ("3 年 TCO", "119.6 万元", "613.4 万元", "119.9 万元", "不含人力"),
        ("交付周期", "4–6 周", "16–24 周", "4–6 周", "含采购/到货/适配"),
        ("适用条件", "数据可出域、接受 API 依赖", "数据不出域 / 离线 / 强合规", "已有 ≥4 台 32 核节点", "方案 B 需额外机房电力"),
        ("推荐结论", "★ 推荐", "仅在合规强制时选", "次选（时延更高）", "详见 05/06 页"),
    ]
    for i, vals in enumerate(rows):
        b.row(ws, r + 1 + i, vals, widths, zebra=(i % 2 == 1),
              fmts=["td", "td", "td", "td", "td"])
        ws.set_row(r + 1 + i, 18)

    # TCO 表放在摘要页下半部分
    cr = 21
    ws.merge_range(cr, 0, cr, 4, "3 年 TCO 构成（万元）", b.f["h2_accent"])
    b.hdr(ws, cr + 1, ["方案", "Capex", "电费", "维保", "云 token"])
    tco_rows = []
    for key, name in (("A", "方案 A 云端"), ("B", "方案 B 本地"), ("CPU", "CPU 变体")):
        meta = M["bom_meta"][key]
        tco_rows.append((name,
                         meta["capex_with_contingency"] / 1e4,
                         meta["electricity_month"] * 36 / 1e4,
                         meta["maintenance_month"] * 36 / 1e4,
                         meta["cloud_month"] * 36 / 1e4))
    for i, vals in enumerate(tco_rows):
        b.row(ws, cr + 2 + i, vals, [24, 16, 16, 16, 16], zebra=(i % 2 == 1),
              fmts=["td", "td_dec", "td_dec", "td_dec", "td_dec"])
        ws.set_row(cr + 2 + i, 18)
    ws.merge_range(cr + 5, 0, cr + 5, 4,
                   "口径：3 年、不含人力；云 token 按 4 元/百万输入、12 元/百万输出估算。"
                   "注：MaaS 当前在售 V4-Flash 284B（2026 过渡），V4.1 Flash 552B 预计 2027 上架；119.6 万按 552B 官方价 1.5–2× 估算。",
                   b.f["note"])
    ws.set_row(cr + 5, 34)

    ws.set_h_pagebreaks([27])
    fs = 28
    ws.merge_range(fs, 0, fs, 4, "五个关键发现", b.f["h2_accent"])
    findings = [
        "① 50 并发不是 50 路实时视频：按 200 次分析/日、12 个同时分析、8 个同时对话建模；50 个同时提交时排队 4–5 波，末位约 45 分钟完成（估算，非 p95）。",
        "② 平台 86% 墙钟花在 CPU 本地测量（P3/P4，0 token），所以“加 GPU 卡”不能线性加速全链路；卡主要卸载检测与解码。",
        "③ 300I Duo 对统计/监测类收益最大（CPU -50~65%），对交通深析仅约 -10%；3 张卡换 1 台节点，capex 基本持平。",
        "④ LLM 峰值 7,000 输入 tok/s / 500 输出 tok/s，需 128K 上下文、40 并发、600k TPM；DeepSeek 官方 API 并发上限 2,500，余量充足。",
        "⑤ 本地 552B 模型（W8A8 约 552 GB）单节点 8×64 GB 放不下，至少 2 节点/副本；2 副本 4 节点无 N+1，生产高可用需第 3 副本。",
    ]
    for i, t in enumerate(findings):
        ws.merge_range(fs + 1 + i, 0, fs + 1 + i, 4, t, b.f["body"])
        ws.set_row(fs + 1 + i, 30)

    chart = b.wb.add_chart({"type": "column", "subtype": "stacked"})
    for idx, (name, color) in enumerate([("Capex", INK), ("3 年电费", TEAL), ("3 年维保", GOLD), ("3 年云 token", ACCENT)]):
        chart.add_series({
            "name": name,
            "categories": f"='01_结论摘要'!$A${cr+3}:$A${cr+5}",
            "values": f"='01_结论摘要'!${chr(66+idx)}${cr+3}:${chr(66+idx)}${cr+5}",
            "fill": {"color": color},
        })
    chart.set_y_axis({"num_format": "0", "name": "万元"})
    b.chart_style(chart, "3 年 TCO：云端约为本地的 1/5", 700, 300)
    ws.insert_chart(fs + 7, 0, chart, {"x_offset": 8, "y_offset": 6})
    return ws



def sheet_cv(b: Book):
    ws = b.wb.add_worksheet("05_CV算力对比")
    widths = [24, 22, 22, 22, 46]
    b.setup(ws, "05 · CV 算力对比", "300I Duo 不是“万能加速卡”：它卸载检测与解码，但平台 86% 墙钟在 CPU 测量。", 5, widths)

    ws.merge_range(4, 0, 4, 4, "A. 规划假设（缺官方 YOLOX benchmark，全部标注）", b.f["h2_accent"])
    b.hdr(ws, 5, ["项目", "规划值", "单位", "依据", "置信度"])
    rows = [
        ("Atlas 300I Duo 算力", "280 TOPS INT8 / 140 TFLOPS FP16", "—", "代理商 datasheet；官方页 403", "B-"),
        ("显存 / 功耗", "96 GB LPDDR4X / 150 W", "—", "同上；单槽 FHFL PCIe 4.0 x16", "B-"),
        ("YOLOX-S 640 单卡吞吐（规划）", "300", "fps/卡", "无 benchmark；按 280 TOPS 的 0.28% MFU 保守取值", "C"),
        ("CPU YOLOX-S 吞吐（实测推算）", "2.78", "fps/核", "320 tiles / 115 CPU·s（Mac 代理，非 640 帧）", "C"),
        ("峰值检测需求（12 并发）", "约 150", "fps", "2fps×6×6 切片等效 + 交通少量（估算）", "C"),
        ("单卡余量", "2× / 整机 6×", "—", "150 vs 300 fps（单卡）；3 卡合计 900 fps", "C"),
    ]
    for i, vals in enumerate(rows):
        b.row(ws, 6 + i, list(vals), widths, zebra=(i % 2 == 1),
              fmts=["td", "td", "td_c", "td", "td_c"])
        ws.set_row(6 + i, 28)

    ws.merge_range(13, 0, 13, 4, "B. 分任务 CPU 消耗：卡只对检测主导的任务有效", b.f["h2_accent"])
    b.hdr(ws, 14, ["任务类别", "CPU core-min 无卡", "CPU core-min 有卡", "降幅", "时延：无卡 → 有卡（秒）"])
    rows = [
        ("短交通深析（≤60s）", 32, 29, "-9%", "507 → 456"),
        ("长交通深析（5–15min）", 50, 45, "-10%", "1,063 → 957"),
        ("统计 / 区域监测", 37, 13, "-65%", "280 → 168"),
        ("对话 / 取证", 2, 2, "0%", "45 → 45"),
    ]
    for i, vals in enumerate(rows):
        b.row(ws, 15 + i, list(vals), widths, zebra=(i % 2 == 1),
              fmts=["td", "td_num", "td_num", "td_c", "td_c"])
        ws.set_row(15 + i, 18)

    ws.set_h_pagebreaks([19])
    ws.merge_range(19, 0, 19, 4, "C. 节点与成本：卡方案与 CPU 方案基本持平", b.f["h2_accent"])
    b.hdr(ws, 20, ["指标", "300I Duo 方案", "纯 CPU 方案", "差异", "说明"])
    rows = [
        ("Worker 节点", "3 台 × 32 核", "4 台 × 32 核", "-1 台", "卡卸载检测后 4 槽/节点，CPU 方案 3 槽/节点"),
        ("vCPU（Worker）", "96", "128", "-32", "通用计算总 vCPU：140 vs 172"),
        ("同时分析槽位", "12", "12", "0", "都按 12 个设计"),
        ("短交通单次时延（估算）", "约 7.6 min", "约 8.5 min", "-11%", "n=1 样本；非 p95"),
        ("统计单次时延（估算）", "约 2.8 min", "约 4.7 min", "-40%", "n=3 样本；非 p95"),
        ("Capex（含预备费）", "69.7 万", "69.0 万", "+0.7 万", "3 张卡 ≈ 1 台节点"),
        ("3 年 TCO", "119.6 万", "119.9 万", "-0.3 万", "差异在电费/维保"),
        ("一次性适配成本", "15 万（6 人周）", "0", "+15 万", "ATC 转 OM + 精度回归 + CANN 集成；卡已具备则不计"),
    ]
    for i, vals in enumerate(rows):
        b.row(ws, 21 + i, list(vals), widths, zebra=(i % 2 == 1),
              fmts=["td", "td_c", "td_c", "td_c", "td"])
        ws.set_row(21 + i, 24)

    ws.merge_range(30, 0, 30, 4, "D. 结论：什么情况下选卡 / 选 CPU", b.f["h2_accent"])
    bullets = [
        "① 卡已具备（OpenLab 已有 300I Duo 或可复用）：直接用。统计/监测占比越高收益越大；3 张卡给每台 Worker 1 张，留 2× 检测余量。",
        "② 新购且预算敏感：纯 CPU 方案 capex 低 0.7 万、少 6 人周适配；代价是统计类时延 +40%、CPU 余量更紧。",
        "③ 若 SLA 要求“统计/监测 5 分钟内出结果”或未来接入 20+ 路视频：选卡；若只做事后交通深析、并发 ≤12：CPU 够用。",
        "④ 无论选哪条：先做 YOLOX-S 640 的 ATC 转换与 3 段视频精度回归（mAP 下降 ≤1%），否则卡方案不上生产。",
    ]
    for i, t in enumerate(bullets):
        ws.merge_range(31 + i, 0, 31 + i, 4, t, b.f["body"])
        ws.set_row(31 + i, 26)

    ws.merge_range(36, 0, 36, 4,
                   "风险：310P 是较老架构，需确认供货周期与 CANN 支持窗口；1 卡/节点还要验证 CANN 多进程共享（4 个 worker 进程），"
                   "若必须独占则 2 卡/节点、capex +7.5 万；华为官方未给 YOLOX-S benchmark，300 fps 是本表假设，POC 必须实测 P50/P99。",
                   b.f["note"])
    ws.set_row(36, 34)
    return ws

def sheet_llm(b: Book):
    ws = b.wb.add_worksheet("06_LLM方案对比")
    widths = [24, 26, 26, 20, 18, 18, 30]
    b.setup(ws, "06 · LLM 方案对比", "云端按 token 付费，本地按峰值买卡：50 并发下云端便宜约 5 倍。", 7, widths)

    ws.merge_range(4, 0, 4, 6, "A. 需求：吞吐、并发、上下文", b.f["h2_accent"])
    b.hdr(ws, 5, ["指标", "数值", "", "口径 / 来源", "", "", ""])
    rows = [
        ("每日输入 / 输出 token", "41.6 M / 1.75 M", "冷跑口径，含 1,000 个对话回合"),
        ("每月输入 / 输出 token", "1,248 M / 52 M", "× 30 天"),
        ("峰值瞬时输入", "5,131 tok/s", "12 个分析任务 + 8 个对话回合同时刻"),
        ("设计输入 / 输出", "7,000 / 500 tok/s", "5,131 ×1.36，取整 7,000（工程下限）"),
        ("外部 API 并发", "40", "在途 20 × 2；DeepSeek 官方上限 2,500"),
        ("上下文", "128K（p95 48K）", "45 帧 × 640px ≈ 3–5 万图像 token"),
        ("TPM / RPM", "600k / 300", "设计 420k × 1.43；RPM 留 5.7×"),
        ("每日 token 配额", "62.4 M", "41.6M × 1.5"),
    ]
    for i, (k, v, note) in enumerate(rows):
        ws.write(6 + i, 0, k, b.f["td"])
        ws.merge_range(6 + i, 1, 6 + i, 2, v, b.f["td_c"])
        ws.merge_range(6 + i, 3, 6 + i, 6, note, b.f["td"])
        ws.set_row(6 + i, 26)

    ws.merge_range(15, 0, 15, 6, "B. 方案 A：华为云 MaaS（优先推荐）", b.f["h2_accent"])
    b.hdr(ws, 16, ["项目", "华为云 MaaS", "DeepSeek 官方 API", "说明", "", "", ""])
    rows = [
        ("可用模型", "V4-Flash（284B，2026 过渡）", "V4.1 Flash（552B，2027 预计）", "V4.1 Flash 预计 2027 上架；过渡期用 284B，需做质量回归"),
        ("上下文 / 输出", "1M / 未公开", "1M / 384K", "均满足 128K 需求"),
        ("并发 / 限流", "未公开（需工单）", "2,500 并发", "50 并发远低于官方上限"),
        ("单价（元/百万 token）", "未公开（官方峰价 2–4×）", "输入 1–2 / 输出 4–8", "按官方峰谷价；本表基准 4 / 12"),
        ("月度 token 费", "约 0.6–1.1 万元", "约 0.15–0.29 万元", "1,300 M token/月，含图像 token 波动"),
        ("3 年 token 费", "约 20–40 万元", "约 5.3–10.5 万元", "不含网络/网关/人力"),
    ]
    for i, vals in enumerate(rows):
        b.row(ws, 17 + i, list(vals) + ["", "", ""], widths, zebra=(i % 2 == 1),
              fmts=["td", "td", "td", "td", "td", "td", "td"])
        ws.merge_range(17 + i, 3, 17 + i, 6, vals[3], b.f["td"])
        ws.set_row(17 + i, 40 if i == 0 else 32)
    ws.merge_range(23, 0, 23, 6,
                   "注：MaaS 当前在售 284B；V4.1 Flash 552B 预计 2027 上架，本表 TCO 按 552B 官方价 1.5–2× 估算；过渡期 284B 需重估质量/单价。",
                   b.f["small"])
    ws.set_row(23, 30)

    ws.set_h_pagebreaks([24])
    ws.merge_range(25, 0, 25, 6, "C. 方案 B：本地 4×Atlas 800I A2（32×910B）", b.f["h2_accent"])
    b.hdr(ws, 26, ["项目", "数值", "说明", "", "", "", ""])
    rows = [
        ("模型 / 量化", "V4.1 Flash 552B / W8A8", "权重约 552GB；FP16 约 1.1TB 放不下"),
        ("单副本卡数", "16 卡（2 节点）", "16×64GB=1TB，权重 + KV/激活"),
        ("副本数 / 总卡数", "2 / 32 卡", "4 台 Atlas 800I A2；2 副本 active-active"),
        ("prefill / decode", "8,000 / 1,600 tok/s", "每副本 4,000 / 800（估算，无官方 benchmark）"),
        ("峰值利用率", "87.5% / 31%", "7,000 ÷ 8,000；500 ÷ 1,600"),
        ("N+1", "失 1 副本 → 4,000 tok/s", "低于 7,000 峰值；生产高可用需第 3 副本（+2 节点）"),
        ("Capex / 3 年 TCO", "423.9 万 / 613.4 万", "含 32kW 配电、200GE、维保、电费"),
    ]
    for i, vals in enumerate(rows):
        ws.write(27 + i, 0, vals[0], b.f["td"])
        ws.merge_range(27 + i, 1, 27 + i, 2, vals[1], b.f["td_c"])
        ws.merge_range(27 + i, 3, 27 + i, 6, vals[2], b.f["td"])
        ws.set_row(27 + i, 30)

    ws.merge_range(35, 0, 35, 6, "D. 盈亏平衡：本地只有在 39 B token/月以上才更便宜（含 capex 摊薄）", b.f["h2_accent"])
    b.hdr(ws, 36, ["月 token（B）", "云端月费（万元）", "本地月费（万元）", "", "", "", ""])
    cloud_per_b = M["cloud"]["monthly"] / M["cloud"]["monthly_tokens_m"] * 1000 / 1e4
    local_month = (M["bom_meta"]["B"]["total_month"]
                   + M["bom_meta"]["B"]["capex_with_contingency"] / 36) / 1e4
    xs = [0, 8, 16, 24, 32, 40]
    for i, x in enumerate(xs):
        ws.write_number(37 + i, 0, x, b.f["td_dec"])
        ws.write_number(37 + i, 1, round(x * cloud_per_b, 1), b.f["td_dec"])
        ws.write_number(37 + i, 2, round(local_month, 1), b.f["td_dec"])
        ws.merge_range(37 + i, 3, 37 + i, 6, "", b.f["td"])

    chart = b.wb.add_chart({"type": "line"})
    chart.add_series({"name": "云端 API", "categories": "='06_LLM方案对比'!$A$38:$A$43",
                      "values": "='06_LLM方案对比'!$B$38:$B$43",
                      "line": {"color": ACCENT, "width": 2.5}, "marker": {"type": "circle", "size": 5, "fill": {"color": ACCENT}}})
    chart.add_series({"name": "本地 4×Atlas 800I A2", "categories": "='06_LLM方案对比'!$A$38:$A$43",
                      "values": "='06_LLM方案对比'!$C$38:$C$43",
                      "line": {"color": INK, "width": 2.0, "dash_type": "dash"}, "marker": {"type": "none"}})
    chart.set_x_axis({"name": "月 token（十亿）"})
    chart.set_y_axis({"name": "万元/月", "num_format": "0"})
    b.chart_style(chart, "盈亏平衡点约 39.4 B token/月（当前 1.3 B）", 620, 300)
    ws.set_h_pagebreaks([44])
    ws.merge_range(44, 0, 44, 6, "E. 盈亏平衡曲线（按 4 元/百万输入、12 元/百万输出估算）", b.f["h2_accent"])
    ws.insert_chart(45, 0, chart, {"x_offset": 6, "y_offset": 4})

    ws.merge_range(68, 0, 68, 6,
                   "结论：当前 1.3 B token/月的规模，云端 3 年约 20–40 万元，本地约 613 万元。"
                   "本地只在“数据不出域/离线/超大规模（>39 B/月）”时成立；且 552B 在 910B 上的吞吐无公开基准，必须先 POC。",
                   b.f["note"])
    ws.set_row(68, 40)
    return ws

def sheet_storage(b: Book):
    ws = b.wb.add_worksheet("07_存储带宽")
    widths = [24, 15, 15, 15, 46]
    b.setup(ws, "07 · 存储与带宽", "按 30–36 MB/分析分钟实测锚点外推；16 TB 是“峰值 + 增长 + 冗余”后的申请值。", 5, widths)

    ws.merge_range(4, 0, 4, 4, "A. 单任务产物（实测）", b.f["h2_accent"])
    b.hdr(ws, 5, ["产物", "42.58s 任务", "468s 任务", "每分析分钟", "说明"])
    rows = [
        ("标注视频", "6.0 MiB", "61.7 MiB", "8–9 MB/min", "H.264 重编码，约为源视频 0.4–0.5×"),
        ("perception.json", "1.8 MiB", "7.2 MiB", "0.9–2.6 MB/min", "轨迹/事件/测量明细"),
        ("player_package.json", "1.3 MiB", "5.0 MiB", "0.6–1.8 MB/min", "前端回放包"),
        ("关键帧 + ROI 证据", "1.3 MiB", "2.8 MiB", "0.4–1.8 MB/min", "JPEG 截图/放大片"),
        ("报告（4 份）", "0.13 MiB", "0.4 MiB", "—", "中英 md/html"),
        ("源视频", "13.6 MiB", "149 MiB", "19–20 MB/min", "720p 实测；1080p/4K 更高"),
        ("合计（含源）", "24.8 MiB", "227 MiB", "29–35 MB/min", "两条独立样本同区间"),
    ]
    for i, vals in enumerate(rows):
        b.row(ws, 6 + i, list(vals), widths, zebra=(i % 2 == 1),
              fmts=["td", "td_c", "td_c", "td_c", "td"])
        ws.set_row(6 + i, 25)

    ws.merge_range(14, 0, 14, 4, "B. 容量测算：日/月/90 天/12 个月", b.f["h2_accent"])
    b.hdr(ws, 15, ["口径", "数值", "单位", "计算式", "说明"])
    rows = [
        ("每日新增（200 次 + 1,000 回合）", round(M["daily"]["artifact_gb"], 1), "GB", "200×93MB + 1,000×5MB", "短片 30 / 长片 300 / 统计 120 / 对话 5"),
        ("每月新增", round(M["storage"]["monthly_tb"], 2), "TB", "× 30 天", "按自然日"),
        ("90 天热数据", round(M["storage"]["hot_90d_tb"], 2), "TB", "日增 × 90", "在线可检索"),
        ("峰值日系数", 1.5, "×", "—", "活动/批量导入"),
        ("文件系统/版本开销", 1.2, "×", "—", "快照/临时文件"),
        ("90 天峰值需求", round(M["storage"]["hot_peak_tb"], 2), "TB", "× 1.5 × 1.2", "模型值"),
        ("热存储申请", M["storage"]["hot_request_tb"], "TB", "取整并留 4.4× 余量", "覆盖 1080p/4K、512MB 上传、未来增长"),
        ("12 个月冷归档", round(M["storage"]["cold_year_tb"], 2), "TB", "月增 × 12 × 50%", "压缩后"),
        ("冷存储申请", M["storage"]["cold_request_tb"], "TB", "—", "备份 NAS"),
    ]
    for i, vals in enumerate(rows):
        b.row(ws, 16 + i, list(vals), widths, zebra=(i % 2 == 1),
              fmts=["td", "td_dec", "td_c", "td", "td"])
        ws.set_row(16 + i, 18)

    ws.set_h_pagebreaks([26])
    ws.merge_range(26, 0, 26, 4, "C. 带宽与 IOPS", b.f["h2_accent"])
    b.hdr(ws, 27, ["指标", "数值", "单位", "计算式", "说明"])
    rows = [
        ("峰值上传", "107", "Mbps", "12 并发 × 200MB ÷ 180s × 8", "512MB 上限上传时更高"),
        ("峰值下载/回放", "214", "Mbps", "上传 × 2", "多人同时回放"),
        ("内网带宽", "10", "GbE", "存储 ↔ Worker", "对象存储与计算同交换机"),
        ("WAN 出口", "1", "Gbps", "—", "含远程访问/备份"),
        ("存储 IOPS", "3,000", "IOPS", "12 并发读写", "机械盘 RAID6 可满足"),
        ("DB 存储", "1", "TB", "73k 视频/年", "当前 104MB；元数据增长慢"),
    ]
    for i, vals in enumerate(rows):
        b.row(ws, 28 + i, list(vals), widths, zebra=(i % 2 == 1),
              fmts=["td", "td_c", "td_c", "td", "td"])
        ws.set_row(28 + i, 28)

    ws.merge_range(35, 0, 35, 4,
                   "注：实测均为 720p、单机、单样本；1080p 源视频约为 720p 的 2–3×，4K 更高。"
                   "本表按 30–36 MB/分析分钟并留 5× 余量，1080p 上线后需用首月实测重算。",
                   b.f["note"])
    ws.set_row(35, 32)
    return ws

def _bom_sheet(b: Book, name: str, title: str, subtitle: str, key: str):
    ws = b.wb.add_worksheet(name)
    widths = [5, 10, 26, 44, 8, 13, 13, 36, 8]
    b.setup(ws, title, subtitle, 9, widths)
    lines = M["bom"][key]
    b.hdr(ws, 4, ["序号", "类别", "资源项", "规格", "数量", "单价（元）", "金额（元）", "备注", "等级"])
    subtotal = 0
    for i, ln in enumerate(lines):
        r = 5 + i
        amt = ln["qty"] * ln["unit_price"]
        subtotal += amt
        ws.write_number(r, 0, i + 1, b.f["td_c"])
        ws.write(r, 1, ln["category"], b.f["td_c"])
        ws.write(r, 2, ln["item"], b.f["td"])
        ws.write(r, 3, ln["spec"], b.f["td"])
        ws.write_number(r, 4, ln["qty"], b.f["td_c"])
        ws.write_number(r, 5, ln["unit_price"], b.f["td_num"])
        ws.write_formula(r, 6, f"=E{r+1}*F{r+1}", b.f["td_num"], amt)
        ws.write(r, 7, ln["note"], b.f["td"])
        ws.write(r, 8, ln["grade"], b.f["td_c"])
        ws.set_row(r, 28)
    sr = 5 + len(lines)
    ws.merge_range(sr, 0, sr, 5, "Capex 小计（不含预备费）", b.f["total_td_l"])
    ws.write_formula(sr, 6, f"=SUM(G6:G{sr})", b.f["total_td"], subtotal)
    ws.merge_range(sr, 7, sr, 8, "", b.f["total_td"])
    cont = round(subtotal * 0.10)
    ws.merge_range(sr + 1, 0, sr + 1, 5, "预备费 10%（价格/配置浮动）", b.f["td"])
    ws.write_formula(sr + 1, 6, f"=G{sr+1}*0.1", b.f["td_num"], cont)
    ws.merge_range(sr + 1, 7, sr + 1, 8, "建议保留", b.f["td"])
    total = subtotal + cont
    ws.merge_range(sr + 2, 0, sr + 2, 5, "Capex 合计", b.f["total_td_l"])
    ws.write_formula(sr + 2, 6, f"=G{sr+1}+G{sr+2}", b.f["total_money"], total)
    ws.merge_range(sr + 2, 7, sr + 2, 8, "不含机房土建/人力", b.f["total_td"])

    # TCO summary
    tr = sr + 4
    if len(lines) > 12:
        ws.set_h_pagebreaks([tr])
    ws.merge_range(tr, 0, tr, 8, "3 年 TCO 汇总（不含人力）", b.f["h2_accent"])
    ws.merge_range(tr + 1, 0, tr + 1, 1, "项目", b.f["th"])
    ws.merge_range(tr + 1, 2, tr + 1, 3, "金额（万元）", b.f["th"])
    ws.merge_range(tr + 1, 4, tr + 1, 8, "说明", b.f["th"])
    ws.set_row(tr + 1, 26)
    meta = M["bom_meta"][key]
    rows = [
        ("Capex（含预备费）", meta["capex_with_contingency"] / 1e4, "一次性"),
        ("3 年电费", meta["electricity_month"] * 36 / 1e4, "PUE 1.5、0.8 元/kWh"),
        ("3 年维保", meta["maintenance_month"] * 36 / 1e4, "按 capex 6%/年"),
        ("3 年云 token", meta["cloud_month"] * 36 / 1e4, "仅方案 A/CPU 变体"),
        ("3 年合计", meta["tco_3y"] / 1e4, "不含人力/机房土建"),
    ]
    for i, (k, v, note) in enumerate(rows):
        rr = tr + 2 + i
        ws.merge_range(rr, 0, rr, 1, k, b.f["td"])
        ws.merge_range(rr, 2, rr, 3, f"{v:,.1f}", b.f["td_dec"])
        ws.merge_range(rr, 4, rr, 8, "　" + note, b.f["td_indent"])
        ws.set_row(rr, 24)

    ws.merge_range(tr + 7, 0, tr + 7, 8,
                   "价格口径：C 级估算，参考 2026-11 公开成交/挂牌价；含税、折扣、3 年维保均需商务确认。"
                   "未含机房土建、网络专线、人力与迁移成本。",
                   b.f["note"])
    ws.set_row(tr + 7, 30)
    if len(lines) > 12:
        notes = [
            "① 含 4 台 Atlas 800I A2（32×910B 64GB）、200GE 交换机、32kW 配电/制冷；不含模型权重采购（开源权重免费，但需适配/调优）。",
            "② 交期 16–24 周；建议先做 2 周 POC：验证 552B 在 910B 上的 prefill/decode、1M 上下文、视觉输入与精度回归。",
            "③ 若华为要求严格 1P1D + N+1，本地方案需 8 台节点（64 卡），capex 约 732 万元（含 10% 预备费），此时云端方案的相对优势更大。",
        ]
        for i, t in enumerate(notes):
            ws.merge_range(tr + 9 + i, 0, tr + 9 + i, 8, t, b.f["body"])
            ws.set_row(tr + 9 + i, 34)
    return ws


def sheet_bom_a(b: Book):
    return _bom_sheet(b, "08_方案A清单", "08 · 方案 A 清单（云端 LLM + 300I Duo）",
                      "推荐方案：capex 约 69.7 万元；token 费按用量另计。", "A")


def sheet_bom_b(b: Book):
    return _bom_sheet(b, "09_方案B清单", "09 · 方案 B 清单（本地 LLM + 300I Duo）",
                      "合规方案：capex 约 423.9 万元；含 4×Atlas 800I A2（32 卡）。", "B")


def sheet_request(b: Book):
    ws = b.wb.add_worksheet("10_资源申请")
    widths = [5, 12, 26, 46, 8, 10, 38]
    b.setup(ws, "10 · 资源申请清单", "可直接提交的版本：先列两方案共用，再列差异项。", 7, widths)

    ws.merge_range(4, 0, 4, 6, "A. 通用计算与机房（方案 A / B 共用）", b.f["h2_accent"])
    b.hdr(ws, 5, ["序号", "类别", "资源项", "规格", "数量", "优先级", "用途 / 必要性"])
    common = [
        ("计算", "API / Web 节点", "8 vCPU / 32GB / 2×480GB SSD", 2, "P0", "双活接入；50 会话、20 rps"),
        ("计算", "CV Worker 节点", "32 vCPU / 128GB / 2×1.92TB NVMe", 3, "P0", "12 个同时分析任务；N+1"),
        ("AI", "Atlas 300I Duo", "2×Ascend 310P / 96GB / 150W", 3, "P1", "检测/解码卸载；每 Worker 1 张"),
        ("数据", "数据库节点", "8 vCPU / 32GB / 2×960GB NVMe", 2, "P0", "PostgreSQL 主备"),
        ("存储", "对象存储节点", "8 vCPU / 64GB / 12×4TB RAID6", 1, "P0", "16TB 热区；MinIO/S3"),
        ("存储", "备份 NAS", "16TB 可用 / 10GbE", 1, "P1", "冷归档/快照"),
        ("运维", "管理/监控节点", "4 vCPU / 16GB / 500GB", 1, "P1", "Prometheus/Grafana/Loki"),
        ("网络", "10GbE 交换机", "24×10GbE + 4×25GbE", 2, "P0", "存储/计算内网，堆叠冗余"),
        ("网络", "防火墙/路由器", "1Gbps 出口 / VPN", 1, "P0", "OpenLab 边界"),
        ("机房", "机柜/PDU/UPS", "42U / 8kW / UPS 15min", 1, "P0", "方案 A 单柜"),
        ("存储", "热/冷容量", "16TB 热 + 16TB 冷", 1, "P0", "90 天热 + 1 年归档"),
    ]
    for i, vals in enumerate(common):
        b.row(ws, 6 + i, [i + 1] + list(vals), widths, zebra=(i % 2 == 1),
              fmts=["td_c", "td_c", "td", "td", "td_c", "td_c", "td"])
        ws.set_row(6 + i, 22)

    ws.merge_range(18, 0, 18, 6, "B. 方案 A 增量（华为云 MaaS）", b.f["h2_accent"])
    b.hdr(ws, 19, ["序号", "类别", "资源项", "规格 / 配额", "数量", "优先级", "用途 / 必要性"])
    rows = [
        ("1", "LLM", "华为云 MaaS 配额", "2026 过渡 V4-Flash（284B）；V4.1 Flash 552B 预计 2027 上架；600k TPM / 40 并发 / 300 RPM / 128K", "1 套", "P0", "分析 + 对话推理；按 token 计费"),
        ("2", "LLM", "每日 token 配额", "62.4 M tokens/日", "1 套", "P0", "41.6M 基准 × 1.5"),
        ("3", "LLM", "LLM 网关", "4 vCPU / 16GB / OpenAI 兼容", "1 台", "P1", "密钥/限流/重试/多模型路由"),
        ("4", "网络", "专线/公网出口", "1Gbps，低延迟到 MaaS region", "1 条", "P0", "模型调用；SLA 99.9%"),
    ]
    for i, vals in enumerate(rows):
        b.row(ws, 20 + i, list(vals), widths, zebra=(i % 2 == 1),
              fmts=["td_c", "td_c", "td", "td", "td_c", "td_c", "td"])
        ws.set_row(20 + i, 40 if i == 0 else 22)

    ws.merge_range(25, 0, 25, 6, "C. 方案 B 增量（本地 LLM）", b.f["h2_accent"])
    b.hdr(ws, 26, ["序号", "类别", "资源项", "规格", "数量", "优先级", "用途 / 必要性"])
    rows = [
        ("1", "LLM", "Atlas 800I A2", "8×Ascend 910B 64GB / 512GB HBM / 8×200GE", "4 台", "P0", "552B W8A8，2 副本（32 卡）"),
        ("2", "网络", "200GE 交换机", "32×200GE / 冗余电源", "1 台", "P1", "910B 节点互联"),
        ("3", "机房", "配电/制冷扩容", "新增 32kW IT 负载，2 柜", "1 套", "P0", "4 台 910B 服务器"),
        ("4", "LLM", "模型适配/POC", "vLLM-Ascend / MindIE 调优、精度回归", "1 项", "P0", "552B 在 910B 上的吞吐无公开基准"),
        ("5", "人力", "驻场/运维", "1 人 × 3 个月上线", "1 项", "P1", "部署、监控、故障处理"),
    ]
    for i, vals in enumerate(rows):
        b.row(ws, 27 + i, list(vals), widths, zebra=(i % 2 == 1),
              fmts=["td_c", "td_c", "td", "td", "td_c", "td_c", "td"])
        ws.set_row(27 + i, 34)

    ws.merge_range(34, 0, 34, 6, "D. 审批与交付", b.f["h2_accent"])
    sign = [
        ("申请部门", "平台架构组 / 视频智能分析项目组"),
        ("申请金额", "方案 A：Capex 69.7 万元 + 云 token 约 0.56 万元/月；方案 B：Capex 423.9 万元"),
        ("期望到货", "方案 A 4–6 周；方案 B 16–24 周（含 910B 交期与 POC）"),
        ("审批", "部门负责人：____________　财务：____________　OpenLab 资源管理员：____________"),
        ("日期", "2026 年 11 月 ____ 日"),
    ]
    for i, (k, v) in enumerate(sign):
        ws.merge_range(35 + i, 0, 35 + i, 1, k, b.f["body_b"])
        ws.merge_range(35 + i, 2, 35 + i, 6, v, b.f["body"])
        ws.set_row(35 + i, 30)
    return ws


def sheet_risk(b: Book):
    ws = b.wb.add_worksheet("11_风险验证")
    widths = [6, 30, 10, 10, 38, 10]
    b.setup(ws, "11 · 风险与验证", "所有“估算”在上线前必须变成“实测”；否则不承诺 SLA。", 6, widths)

    ws.merge_range(4, 0, 4, 5, "A. 风险登记（按影响排序）", b.f["h2_accent"])
    b.hdr(ws, 5, ["ID", "风险", "影响", "概率", "缓解措施", "责任"])
    risks = [
        ("R1", "性能锚点是单机单样本，CPU 秒未采样", "高", "高", "上线前跑 8h/12 并发压测；采集 cgroup CPU/RSS/IO", "平台"),
        ("R2", "300I Duo 无 YOLOX-S 官方 benchmark；ATC 转换/精度回归未做；4 进程共享 1 卡未验证", "高", "中", "2 周 POC：ATC→OM、ais_bench P50/P99、3 段视频 mAP 回归、多进程共享/切分", "算法"),
        ("R3", "310P 架构较老，供货/支持窗口不确定", "中", "中", "向华为确认 3 年供货与 CANN 支持；保留 CPU 回退", "采购"),
        ("R4", "华为云 MaaS 当前仅 V4-Flash（284B），V4.1 Flash（552B）预计 2027 上架", "中", "低", "2026 用 284B 过渡并锁定升级条款；2027 切换前做提示词/质量回归", "商务"),
        ("R5", "MaaS 单价/RPM/TPM/提额未公开", "中", "高", "控制台截屏 + 客户经理报价；合同中写清配额与 429 处理", "商务"),
        ("R6", "本地 552B 在 910B 上无吞吐基准；1P1D 卡数不确定", "高", "高", "华为提供同规模 POC 报告；否则不做容量承诺", "架构"),
        ("R7", "本地 2 副本失 1 降至 4,000 tok/s，低于 7,000 峰值", "中", "中", "第 3 副本或云端 burst；队列降级策略", "架构"),
        ("R8", "存储按 720p 锚点外推，1080p/4K 会超", "中", "中", "首月实测；冷热分层；保留 4.4× 余量", "运维"),
        ("R9", "Worker 默认 2 并发/租户 2，50 并发会在队列卡住", "高", "高", "上调 PANOPTES_WORKERS=4、tenants.max_running_tasks=12，并压测", "平台"),
        ("R10", "512MB 上传 + 1Gbps 出口可能被 12 并发打满", "中", "低", "上传限速/分片；出口 1Gbps；监控重传", "网络"),
        ("R11", "数据出域合规（视频/帧/token）", "高", "中", "方案 B 或私有化；脱敏/审计/区域选择", "合规"),
    ]
    for i, vals in enumerate(risks):
        b.row(ws, 6 + i, list(vals), widths, zebra=(i % 2 == 1),
              fmts=["td_c", "td", "td_c", "td_c", "td", "td_c"])
        ws.set_row(6 + i, 30)

    ws.set_h_pagebreaks([18])
    ws.merge_range(19, 0, 19, 5, "B. 上线前必须完成的 Benchmark（建议 2 周）", b.f["h2_accent"])
    b.hdr(ws, 20, ["ID", "测试", "方法", "通过标准", "产出", "耗时"])
    tests = [
        ("B1", "API 50 会话压测", "k6/Locust 8h，混合浏览/检索/对话", "p95 < 800ms，错误率 < 0.5%", "报告 + 曲线", "1 天"),
        ("B2", "12 并发分析", "7 短片 + 2 长片 + 3 统计，连跑 3 轮", "队列等待 < 5min，A p95 < 10min，B p95 < 20min", "时延/资源曲线", "1 天"),
        ("B3", "300I Duo vs CPU", "同 3 段视频，各 5 次；ais_bench P50/P99", "检测降幅 ≥ 50%；mAP 下降 ≤ 1%", "对比表", "2 天"),
        ("B4", "LLM 7,000 tok/s", "30 分钟持续，40 并发，48K 上下文", "429 < 0.1%，p95 TTFT < 5s", "配额/错误率", "1 天"),
        ("B5", "长上下文视觉", "45 帧/640px，48K 输入，100 次", "成功率 > 99%，无截断", "token 账单", "0.5 天"),
        ("B6", "存储 7 天增长", "200 次/日 × 7 天，含 512MB 峰值", "增长与模型偏差 < 20%", "容量曲线", "7 天"),
        ("B7", "故障切换", "杀 Worker/API/DB 主库", "RTO < 30min，任务不丢", "演练记录", "0.5 天"),
        ("B8", "50 同时提交", "50 个任务同时入队", "p95 完成 < 60min，无 OOM", "队列报告", "0.5 天"),
    ]
    for i, vals in enumerate(tests):
        b.row(ws, 21 + i, list(vals), widths, zebra=(i % 2 == 1),
              fmts=["td_c", "td", "td", "td", "td", "td_c"])
        ws.set_row(21 + i, 30)

    ws.merge_range(30, 0, 30, 5, "C. 上线门禁（全部通过才可承诺 50 并发）", b.f["h2_accent"])
    gates = [
        "① B2/B4 通过，且 1.5× 峰值下无 429、无 OOM；② B3 精度回归通过，卡方案才可上线；③ B6 实测存储增长 < 16TB/90 天；",
        "④ B7 故障演练通过，队列可恢复；⑤ 安全门禁（SSRF/登录限流/Cookie/子进程隔离）复核通过；⑥ 商务确认 MaaS 配额与单价。",
    ]
    for i, t in enumerate(gates):
        ws.merge_range(31 + i, 0, 31 + i, 5, t, b.f["body"])
        ws.set_row(31 + i, 30)
    return ws


def sheet_sources(b: Book):
    ws = b.wb.add_worksheet("12_来源证据")
    widths = [6, 22, 34, 42, 12, 14]
    b.setup(ws, "12 · 来源与证据", "每个关键数字都能回到一个 URL 或一个仓库文件；找不到的写“待实测”。", 6, widths)

    ws.merge_range(4, 0, 4, 5, "A. 官方/公开来源", b.f["h2_accent"])
    b.hdr(ws, 5, ["ID", "结论", "数值", "来源", "类型", "置信度"])
    rows = [
        ("S1", "DeepSeek V4.1 Flash 规格", "552B MoE；输入激活 8B / 输出 16B；1M ctx；原生视觉", "https://www.deepseek.com/news/deepseek-v4-1-flash/", "官方", "高"),
        ("S2", "DeepSeek API 价格", "输入 1/2 元，输出 4/8 元（闲/峰，百万 token）；缓存 0.02/0.04", "https://api-docs.deepseek.com/zh-cn/quick_start/pricing", "官方", "高"),
        ("S3", "DeepSeek API 并发", "deepseek-flash 2,500 并发/账号", "https://api-docs.deepseek.com/zh-cn/quick_start/rate_limit", "官方", "高"),
        ("S4", "华为云 MaaS V4-Flash 部署", "284B；1M ctx；2×8 Snt9b23，1P1D 共 16 卡", "https://support.huaweicloud.com/bestpractice-modelarts/modelarts_ds4_001.html", "官方", "高"),
        ("S5", "Atlas 300I Duo 规格", "2×310P；280 TOPS INT8 / 140 TFLOPS FP16；96GB；150W", "http://www.itsto.com/product/detail_325.html", "第三方转述", "中"),
        ("S6", "Atlas 800I A2 价格", "挂牌 75 万，政采成交 67.95 万/台", "http://www.ccgp-hubei.gov.cn/xydd/202512/xydd_sjcg555476.html", "政府采购", "中"),
        ("S7", "V4.1 Flash 自建门槛", "官方称大规模部署需 2k 卡级 GPU + 存储集群", "https://www.deepseek.com/news/deepseek-v4-1-flash/", "官方", "高"),
    ]
    for i, vals in enumerate(rows):
        for j, v in enumerate(vals):
            if j == 3 and str(v).startswith("http"):
                ws.write_url(6 + i, j, v, b.f["link"])
            else:
                fmt = b.f["td_c"] if j in (0, 4, 5) else b.f["td"]
                ws.write(6 + i, j, v, fmt)
        ws.set_row(6 + i, 48)

    ws.set_h_pagebreaks([15])
    ws.merge_range(15, 0, 15, 5, "B. 仓库实测锚点", b.f["h2_accent"])
    b.hdr(ws, 16, ["ID", "指标", "数值", "证据", "类型", "备注"])
    rows = [
        ("A1", "42.58s 路口端到端", "507.157s（P3P4 436.551s，86.1%）", "var/tasks/task_57b0fc895175c783/.../run_log.json:486-495", "实测", "单样本；P3P4 零 token"),
        ("A2", "42.58s 调用/token", "5 次调用，9,758 入 / 1,246 出", "run_log.json:462-466；HANDOFF-2026-10-31.md:192", "实测", "28/30 窗口缓存命中，非冷跑"),
        ("A3", "468s 长视频", "878.8/1,246.0s；137/248 次；328k/604k 入", "recon/04-pipeline-coupling.md:415", "实测", "n=2，长视频成本二次增长"),
        ("A4", "统计 184s 视频", "279.6/254.5/283.1s；0 模型调用", "specs/013-.../baseline.md:13-18", "实测", "检测主导"),
        ("A5", "区监 19.29s 视频", "70.4/141.9/133.3s（含 HUD）", "specs/014-.../validation.md:30", "实测", "每段 1 次裁决"),
        ("A6", "superpod 320 tiles", "15.8/14.7/12.9/11.6s（1/2/4/8 线程）", "specs/016-.../validation.md:69-72", "实测", "14 CPU，user 115s ≈ 7.3 核"),
        ("A7", "单任务产物", "42.58s：11.2MB/37 文件；468s：78MB/66 文件", "research/capacity/project/workload-facts.md §3.1", "实测", "含/不含源视频 30–36 / 10–16 MB/min"),
        ("A8", "并发控制", "WORKERS=2/副本；租户 2；60s 租约；SKIP LOCKED", "deploy/compose.yaml:200；worker.py:72,81-85", "实测", "50 并发需上调配置"),
    ]
    for i, vals in enumerate(rows):
        b.row(ws, 17 + i, list(vals), widths, zebra=(i % 2 == 1),
              fmts=["td_c", "td", "td", "td", "td_c", "td"])
        ws.set_row(17 + i, 36)

    ws.merge_range(27, 0, 27, 5, "C. 诚实声明", b.f["h2_accent"])
    text = ("本表把“实测”“官方标称”“估算”分开标注。仓库实测均为单机、单样本、720p，不是可复现的 SLA 基线；"
            "300I Duo 的 YOLOX 吞吐、910B 的 552B 吞吐、华为云 MaaS 的单价/配额均为待实测或待商务确认项。"
            "任何对外承诺（50 并发、p95 时延、成本）都必须以 11 页 Benchmark 通过为前提。")
    ws.merge_range(28, 0, 30, 5, text, b.f["box"])
    for rr in (28, 29, 30):
        ws.set_row(rr, 30)
    return ws


def main():
    b = Book()
    sheet_cover(b)
    sheet_summary(b)
    sheet_assumptions(b)
    sheet_load(b)
    sheet_resources(b)
    sheet_cv(b)
    sheet_llm(b)
    sheet_storage(b)
    sheet_bom_a(b)
    sheet_bom_b(b)
    sheet_request(b)
    sheet_risk(b)
    sheet_sources(b)
    b.wb.close()
    print("written", OUT)



def sheet_assumptions(b: Book):
    ws = b.wb.add_worksheet("02_口径与假设")
    widths = [8, 24, 14, 52, 32]
    b.setup(ws, "02 · 口径与假设", "所有数字从这里的口径长出来；改假设，结论要重算。", 5, widths)

    r = 4
    ws.merge_range(r, 0, r, 4, "A. 并发口径：50 并发到底指什么", b.f["h2_accent"])
    b.hdr(ws, 5, ["编号", "口径", "数值", "定义", "为什么这样定"])
    rows = [
        ("C1", "在线并发会话", "50 人", "同一时刻保持登录、可发起操作的用户数", "需求给定值；不等于 50 路视频流"),
        ("C2", "活跃会话", "30 人", "60% 在线用户正在操作；用于 API/对话并发，不乘入分析任务量", "行业经验值，可按实际埋点替换"),
        ("C3", "同时分析任务", "12 个", "已提交、正在 Worker 上执行的分析任务", "由 50 个/高峰小时 × 平均 8.9 分钟 ÷ 60 推出，再乘 1.6 峰值系数"),
        ("C4", "同时对话/取证", "8 个", "Web 对话、ReAct 取证、深推理同时在跑的回合", "250 回合/高峰小时 × 45 秒 ÷ 3600 × 2.5"),
        ("C5", "并发 LLM 请求", "40 个", "同一时刻在途的模型 HTTP 请求（含重试）", "C3+C4≈20，乘 2 倍重试/突发余量"),
        ("C6", "极端同时提交", "50 个", "50 个用户同一分钟各提交 1 个分析", "压力测试口径；4–5 波排队，p95 ≤ 60 分钟"),
    ]
    for i, vals in enumerate(rows):
        b.row(ws, 6 + i, vals, widths, zebra=(i % 2 == 1),
              fmts=["td_c", "td", "td_c", "td", "td"])
        ws.set_row(6 + i, 18)

    r = 13
    ws.merge_range(r, 0, r, 4, "B. 负载假设（Excel 中的可替换参数）", b.f["h2_accent"])
    b.hdr(ws, 14, ["编号", "假设", "数值", "说明", "来源 / 置信度"])
    rows = [
        ("L1", "每用户每日分析数", "4 次", "含 1 次长视频、3 次短片/统计", "运营假设（C）"),
        ("L2", "每日分析任务", "200 次", "50 人 × 4 次", "由 L1 推导"),
        ("L3", "每日对话回合", "1,000 次", "50 人 × 20 回合", "运营假设（C）"),
        ("L4", "任务构成", "60/15/25", "短交通 / 长交通 / 统计监测", "按典型巡检场景假设（C）"),
        ("L5", "平均视频时长", "2.36 分钟", "按次加权：0.6×0.71 + 0.15×7.8 + 0.25×3.07", "仓库实测锚点 + 场景假设"),
        ("L6", "高峰小时占比", "25%", "每日 25% 任务集中在 1 小时", "运营假设（C），可调"),
        ("L7", "峰值系数", "1.6×", "高峰小时内瞬时并发 / 平均并发", "容量工程常用值（C）"),
        ("L8", "CPU 占用假设", "4 核/任务", "42.58s 视频全链路 507s 墙钟按 4 核估算 32 core-min", "审计区间 507–4,058 CPU·s；取中位（C）"),
        ("L9", "单任务存储", "30–300 MB", "短片 30MB、长片 300MB、统计 120MB（含源视频）", "实测 30–36 MB/分析分钟"),
        ("L10", "热数据保留", "90 天", "在线可检索、可回放", "运营策略（C）"),
        ("L11", "冷归档", "12 个月", "低频访问，压缩后约 50%", "运营策略（C）"),
        ("L12", "月工作日", "30 天", "按自然日计费/增长", "简化口径"),
    ]
    for i, vals in enumerate(rows):
        b.row(ws, 15 + i, vals, widths, zebra=(i % 2 == 1),
              fmts=["td_c", "td", "td_c", "td", "td"])
        ws.set_row(15 + i, 26 if i == 7 else 18)

    r = 28
    ws.merge_range(r, 0, r, 4, "C. 余量政策：每一层留多少", b.f["h2_accent"])
    b.hdr(ws, 29, ["层", "资源", "余量", "落地方式", "说明"])
    rows = [
        ("计算", "CPU", "≥25%", "3 节点 × 32 核，12 槽只用 72 核；留 24 核给重试/峰值", "按 N+1 设计，坏 1 台仍能跑 8 槽"),
        ("计算", "内存", "≥30%", "128GB/节点，4 槽 × 8GB + 系统/缓存", "单任务峰值未采样，按 8GB 保守估"),
        ("AI", "300I Duo", "≥2×", "3 张卡，峰值检测需求约 150 fps，单卡规划 300 fps", "无官方 YOLOX benchmark，按保守值"),
        ("LLM", "吞吐", "≥1.3×", "设计 7,000 tok/s，模型瞬时 5,131 tok/s", "另加 600k TPM 配额（1.43×）"),
        ("LLM", "并发", "2×", "40 并发 vs 在途 20", "重试/突发/多标签页"),
        ("存储", "容量", "≥4.4×", "模型 3.65TB（90 天峰值），申请 16TB", "覆盖 1080p/4K、512MB 上传、未来增长"),
        ("网络", "带宽", "2×", "峰值上行 107Mbps，申请 1Gbps", "含下载/回放/备份"),
        ("可用性", "节点", "N+1", "API 2、Worker 3、DB 主备、LLM 2 副本", "本地 LLM 失 1 副本降至 4,000 tok/s，需云 burst"),
    ]
    for i, vals in enumerate(rows):
        b.row(ws, 30 + i, vals, widths, zebra=(i % 2 == 1),
              fmts=["td_c", "td", "td_c", "td", "td"])
        ws.set_row(30 + i, 28)

    r = 39
    ws.merge_range(r, 0, r, 4, "D. 证据分级与不确定性", b.f["h2_accent"])
    b.hdr(ws, 40, ["等级", "含义", "本表用法", "典型数字", "不确定性"])
    rows = [
        ("A", "仓库真实运行产物 / 源码", "时延、token、产物大小", "507s、9,758 token、11MB/任务", "单样本，±40%"),
        ("B", "厂商官方规格 / 公开文档", "卡规格、模型上下文、API 价格", "300I Duo 280 TOPS、1M ctx、¥1–2/M", "官方口径，价格未含折扣"),
        ("C", "本文估算 / 工程假设", "核心数/卡吞吐/峰值系数", "4 核/任务、300 fps/卡、1.6×", "±30–50%，需 POC"),
    ]
    for i, vals in enumerate(rows):
        b.row(ws, 41 + i, vals, widths, zebra=(i % 2 == 1),
              fmts=["td_c", "td", "td", "td", "td"])

    ws.merge_range(45, 0, 45, 4,
                   "重要：仓库实测均为单机单样本，且平台 86% 墙钟是 CPU 本地测量；不能用“加卡/加并发”线性外推。"
                   "所有 C 级数字在采购前必须用 Benchmark 替换（见 11 页）。",
                   b.f["note"])
    ws.set_row(45, 34)
    return ws


def sheet_load(b: Book):
    ws = b.wb.add_worksheet("03_负载模型")
    widths = [22, 26, 12, 12, 12, 13, 13, 10, 12, 12]
    b.setup(ws, "03 · 负载模型", "50 个会话 → 200 次/日 → 12 个并发任务 → 7,000 tok/s 峰值。", 10, widths)

    ws.merge_range(4, 0, 4, 9, "A. 从 50 个在线会话推导并发任务", b.f["h2_accent"])
    b.hdr(ws, 5, ["步骤", "计算", "结果", "", "", "", "", "", "", "说明"])
    funnel = [
        ("1", "在线并发会话", "50", "需求给定"),
        ("2", "每用户每日分析", "4 次", "运营假设（C）"),
        ("3", "50 人 × 4 次/日", "200", "每日分析任务"),
        ("4", "× 高峰小时占比 25%", "50", "高峰小时任务数"),
        ("5", "高峰任务 × 平均 8.9min ÷ 60", "7.4", "高峰平均在途任务"),
        ("6", "× 峰值系数 1.6，向上取整", "12", "设计同时分析任务"),
    ]
    for i, (a, formula, val, note) in enumerate(funnel):
        ws.write(6 + i, 0, a, b.f["td_c"])
        ws.write(6 + i, 1, formula, b.f["td"])
        ws.write(6 + i, 2, val, b.f["td_c"])
        ws.merge_range(6 + i, 3, 6 + i, 9, note, b.f["td"])
        ws.set_row(6 + i, 18)

    ws.merge_range(14, 0, 14, 9, "B. 任务类别与单任务成本（冷跑口径，不含缓存红利）", b.f["h2_accent"])
    b.hdr(ws, 15, ["任务类别", "日任务数", "平均时长\n(min)", "墙钟\n(s)", "CPU core-min\n无卡 / 有卡", "模型调用\n次数", "输入 token\n/任务", "输出 token\n/任务", "产物\n(MB)", "备注"])
    labels = {"A": "短交通深析（≤60s）", "B": "长交通深析（5–15min）", "C": "统计 / 区域监测", "D": "对话 / 取证（每回合）"}
    for i, j in enumerate(M["jobs"]):
        vals = [labels[j["code"]], j["count_day"], j["duration_min"] or "—", j["e2e_s"],
                f"{j['cpu_core_min']:.0f} / {j['cpu_core_min_card']:.0f}", j["calls"],
                j["tokens_in"], j["tokens_out"], j["artifact_mb"],
                "0.71min" if j["code"] == "A" else ("7.8min" if j["code"] == "B" else ("检测主导" if j["code"] == "C" else "单回合"))]
        b.row(ws, 16 + i, vals, widths, zebra=(i % 2 == 1),
              fmts=["td", "td_dec", "td_dec", "td_num", "td_c", "td_dec", "td_num", "td_num", "td_num", "td"])
        ws.set_row(16 + i, 28)

    total = ["合计（分析 + 对话）", 1200, "2.36（分析）", 151730, "9,190 / 7,480", M["daily"]["calls"],
             M["daily"]["tokens_in"], M["daily"]["tokens_out"], round(M["daily"]["artifact_gb"] * 1024), "含对话证据"]
    b.row(ws, 20, total, widths, fmts=["td", "td_dec", "td_dec", "td_num", "td_c", "td_num", "td_num", "td_num", "td_num", "td"])
    for c in range(10):
        ws.write(20, c, total[c], b.f["total_td_l"] if c in (0, 9) else b.f["total_td"])

    ws.merge_range(22, 0, 22, 9, "C. 日/峰值 token、并发与外部 API 配额", b.f["h2_accent"])
    b.hdr(ws, 23, ["指标", "数值", "", "", "口径 / 来源", "", "", "", "", ""])
    peak_rows = [
        ("每日输入 token", "41.6 M", "冷跑口径：A 80k + B 466k + 对话 18k/回合"),
        ("每日输出 token", "1.75 M", "A 2.5k + B 8.3k + 对话 1.2k/回合"),
        ("每月输入 token", "1,248 M", "× 30 天；输出约 52 M/月"),
        ("峰值瞬时输入", "5,131 tok/s", "12 个任务按构成分摊 + 8 个对话回合"),
        ("设计输入吞吐", "7,000 tok/s", "5,131 ×1.36，取整 7,000（工程下限）"),
        ("设计输出吞吐", "500 tok/s", "峰值 264 ×1.9，取整 500（工程下限）"),
        ("外部 API 并发", "40 个", "在途 20 × 2（重试/突发）"),
        ("上下文窗口", "128K（p95 48K）", "45 帧 × 640px ≈ 3–5 万图像 token + 提示词/多轮"),
        ("TPM 配额", "600k", "设计 420k × 1.43"),
        ("RPM 配额", "300", "完成率约 53 RPM × 5.7"),
        ("每日 token 配额", "62.4 M", "41.6M × 1.5"),
    ]
    for i, (k, v, note) in enumerate(peak_rows):
        ws.write(24 + i, 0, k, b.f["td"])
        ws.merge_range(24 + i, 1, 24 + i, 3, v, b.f["td_c"])
        ws.merge_range(24 + i, 4, 24 + i, 9, note, b.f["td"])
        ws.set_row(24 + i, 22)

    ws.merge_range(36, 0, 36, 9,
                   "注：A 的 80k token / 30 次调用为“冷跑保守值”。官方 9,758 token 是 28/30 窗口缓存命中后的数字；"
                   "缓存可把 token 砍 90% 以上，但墙钟几乎不变（CPU 测量是固定成本）。",
                   b.f["note"])
    ws.set_row(36, 30)
    return ws

def sheet_resources(b: Book):
    ws = b.wb.add_worksheet("04_资源测算")
    widths = [10, 24, 32, 24, 8, 8, 8, 40]
    b.setup(ws, "04 · 资源测算总表", "通用计算 + AI 加速 + LLM：每个数字都对应一个并发槽位。", 8, widths)

    ws.merge_range(4, 0, 4, 7, "A. 通用计算资源（方案 A / B 共用）", b.f["h2_accent"])
    b.hdr(ws, 5, ["层级", "组件", "单节点规格", "单节点能力", "方案 A", "方案 B", "CPU 变体", "说明"])
    rows = [
        ("接入", "API / Web 节点", "8 vCPU / 32GB / 2×480GB SSD", "双活，20 rps，p95 < 500ms", 2, 2, 2, "Caddy 前置；50 会话/20 rps"),
        ("计算", "CV Worker 节点", "32 vCPU / 128GB / 2×1.92TB NVMe", "4 槽 × 6 vCPU（有卡）/ 3 槽 × 8 vCPU（无卡）", 3, 3, 4, "12 个同时分析任务；N+1"),
        ("AI", "Atlas 300I Duo", "2×Ascend 310P / 96GB / 150W", "280 TOPS INT8；检测+解码卸载", 3, 3, 0, "每台 Worker 1 张"),
        ("数据", "数据库节点", "8 vCPU / 32GB / 2×960GB NVMe", "PostgreSQL 16 主备，3k IOPS", 2, 2, 2, "元数据/队列/审计"),
        ("存储", "对象存储节点", "8 vCPU / 64GB / 12×4TB RAID6", "40TB 物理可用；申请 16TB 热区", 1, 1, 1, "MinIO/S3；90 天热数据"),
        ("存储", "备份 NAS", "16TB 可用 / 10GbE", "冷归档/快照", 1, 1, 1, "1 年归档"),
        ("运维", "管理/监控节点", "4 vCPU / 16GB / 500GB", "Prometheus/Grafana/Loki", 1, 1, 1, "日志/告警/审计"),
        ("网络", "10GbE 交换机", "24×10GbE + 4×25GbE", "堆叠/冗余", 2, 2, 2, "存储与 Worker 内网"),
        ("网络", "防火墙/路由器", "1Gbps 出口 / VPN", "边界安全", 1, 1, 1, "OpenLab 统一出口"),
        ("机房", "机柜/PDU/UPS", "42U / 8kW PDU / UPS 15min", "单柜", 1, 1, 1, "方案 B 需第二柜"),
    ]
    for i, vals in enumerate(rows):
        b.row(ws, 6 + i, list(vals), widths, zebra=(i % 2 == 1),
              fmts=["td_c", "td", "td", "td", "td_c", "td_c", "td_c", "td"])
        ws.set_row(6 + i, 30)
    # totals
    total_row = ("合计", "通用计算", "", "vCPU / 内存 / AI 卡", 140, 140, 172, "内存：592 / 592 / 720 GB")
    b.row(ws, 16, list(total_row), widths, fmts=["td_c", "td", "td", "td", "td_c", "td_c", "td_c", "td"])
    for c in range(8):
        ws.write(16, c, total_row[c], b.f["total_td_l"] if c < 4 else b.f["total_td"])

    ws.merge_range(18, 0, 18, 7, "B. LLM / AI 增量（方案 B 与方案 A 的差异）", b.f["h2_accent"])
    b.hdr(ws, 19, ["层级", "组件", "规格", "能力/用途", "方案 A", "方案 B", "CPU 变体", "说明"])
    rows = [
        ("LLM", "Atlas 800I A2", "8×Ascend 910B 64GB / 512GB HBM", "552B W8A8，每副本 16 卡；2 副本", 0, 4, 0, "32 卡；严格 1P1D+N+1 需 8 台"),
        ("网络", "200GE 交换机", "32×200GE / 冗余电源", "910B 节点互联", 0, 1, 0, "方案 B 必需"),
        ("LLM", "LLM 网关", "4 vCPU / 16GB", "OpenAI 兼容、限流、重试、密钥", 1, 1, 1, "云/本地都需要"),
        ("机房", "配电/制冷扩容", "新增 32kW IT 负载", "2 柜、双路市电", 0, 1, 0, "方案 B 必需"),
    ]
    for i, vals in enumerate(rows):
        b.row(ws, 20 + i, list(vals), widths, zebra=(i % 2 == 1),
              fmts=["td_c", "td", "td", "td", "td_c", "td_c", "td_c", "td"])

    ws.merge_range(25, 0, 25, 7, "C. 关键配置变更（否则 50 并发会在队列层被卡住）", b.f["h2_accent"])
    bullets = [
        "① Worker 并发：当前 PANOPTES_WORKERS=2/副本、租户 max_running_tasks=2；50 并发需每节点 4 个 worker 进程（3 节点 ×4=12），并同步上调租户并发到 12。",
        "② 队列：DB FOR UPDATE SKIP LOCKED 已支持多副本；60s 租约、10s 心跳，崩溃任务最多重排 2 次——满足 12 并发的领取/恢复语义。",
        "③ 线程：ONNX Runtime / OpenCV / ffmpeg 需限制单任务线程数（建议 2–4），否则 4 个任务会互相抢核，墙钟反而变长。",
        "④ 存储：MinIO 单节点 + RAID6 是单点；生产建议加 1 台备份/纠删码节点，或至少每日快照到 NAS。",
        "⑤ 门禁：上传 512MB、限流 60/min、登录 20/min 保持不变；分析任务走异步队列，不占 API 连接。",
    ]
    for i, t in enumerate(bullets):
        ws.merge_range(26 + i, 0, 26 + i, 7, t, b.f["body"])
        ws.set_row(26 + i, 30)

    ws.merge_range(32, 0, 32, 7,
                   "结论：方案 A/B 的通用计算相同（140 vCPU / 592GB）；差异只在 LLM（4×Atlas 800I A2 + 200GE + 32kW）。"
                   "CPU 变体多 1 台 Worker、少 3 张卡，vCPU 172、内存 720GB。",
                   b.f["note"])
    ws.set_row(32, 34)
    return ws


if __name__ == "__main__":
    main()

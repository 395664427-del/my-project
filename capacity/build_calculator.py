# -*- coding: utf-8 -*-
"""OpenLab 视频分析资源计算器（Excel，无宏，公式实时重算）。"""
from __future__ import annotations
import math
import xlsxwriter

from capacity.calculator_model import calc, DEFAULT, TIERS

OUT = "deliverables/OpenLab_资源评估_交互计算器_v2.1_20261110.xlsx"
INK = "#10243E"; INK2 = "#1D3A5C"; ACCENT = "#E84026"; ACCENT_D = "#B92E18"
GOLD = "#C9922B"; TEAL = "#176B73"; LIGHT = "#F4F7FB"; LIGHT2 = "#E8EFF7"
BORDER = "#CBD6E2"; GRAY = "#5B6B7C"; GREEN = "#2E7D5B"; WHITE = "#FFFFFF"
FONT = "Microsoft YaHei"
R = calc(DEFAULT)


def fmt_money(v): return f"¥{v:,.0f}"


class Book:
    def __init__(self):
        self.wb = xlsxwriter.Workbook(OUT, {"nan_inf_to_errors": True})
        self.wb.set_properties({"title": "OpenLab 视频分析资源计算器",
                                "subject": "用户/并发/视频时长/摄像头可调",
                                "author": "平台架构组", "company": "九问百目"})
        self.f = {}
        self._fmt()

    def fm(self, name, **kw):
        if name not in self.f:
            base = {"font_name": FONT, "font_size": 10, "font_color": INK, "valign": "vcenter"}
            base.update(kw)
            self.f[name] = self.wb.add_format(base)
        return self.f[name]

    def _fmt(self):
        self.fm("band", bold=True, font_size=24, font_color=WHITE, bg_color=INK, indent=1)
        self.fm("band_sub", font_size=10, font_color="#C9D6E6", bg_color=INK, indent=1)
        self.fm("accent", bg_color=ACCENT)
        self.fm("h2", bold=True, font_size=12, font_color=ACCENT)
        self.fm("h3", bold=True, font_size=10.5, font_color=INK)
        self.fm("body", font_size=10, font_color=INK, text_wrap=True, valign="top")
        self.fm("note", font_size=9, font_color=GRAY, text_wrap=True, valign="top")
        self.fm("th", bold=True, font_size=9, font_color=WHITE, bg_color=INK, align="center",
                valign="vcenter", border=1, border_color=INK, text_wrap=True)
        self.fm("td", font_size=9.5, font_color=INK, border=1, border_color=BORDER,
                text_wrap=True, valign="vcenter")
        self.fm("td_alt", font_size=9.5, font_color=INK, border=1, border_color=BORDER,
                bg_color=LIGHT, text_wrap=True, valign="vcenter")
        self.fm("td_c", font_size=9.5, font_color=INK, border=1, border_color=BORDER,
                align="center", valign="vcenter", text_wrap=True)
        self.fm("num", font_size=9.5, font_color=INK, border=1, border_color=BORDER,
                align="right", valign="vcenter", num_format="#,##0")
        self.fm("td_alt", font_size=9.5, font_color=INK, border=1, border_color=BORDER,
                bg_color=LIGHT, text_wrap=True, valign="vcenter")
        self.fm("td_c_alt", font_size=9.5, font_color=INK, border=1, border_color=BORDER,
                bg_color=LIGHT, align="center", valign="vcenter", text_wrap=True)
        self.fm("num1_alt", font_size=9.5, font_color=INK, border=1, border_color=BORDER,
                bg_color=LIGHT, align="right", valign="vcenter", num_format="#,##0.0")
        self.fm("num1", font_size=9.5, font_color=INK, border=1, border_color=BORDER,
                align="right", valign="vcenter", num_format="#,##0.0")
        self.fm("pct", font_size=9.5, font_color=INK, border=1, border_color=BORDER,
                align="right", valign="vcenter", num_format="0%")
        self.fm("money", font_size=9.5, font_color=INK, border=1, border_color=BORDER,
                align="right", valign="vcenter", num_format="¥#,##0")
        self.fm("input", font_size=11, bold=True, font_color=INK, bg_color="#FFF2CC",
                border=2, border_color=GOLD, align="center", valign="vcenter")
        self.fm("input_pct", font_size=11, bold=True, font_color=INK, bg_color="#FFF2CC",
                border=2, border_color=GOLD, align="center", valign="vcenter", num_format="0%")
        self.fm("input_num", font_size=11, bold=True, font_color=INK, bg_color="#FFF2CC",
                border=2, border_color=GOLD, align="right", valign="vcenter", num_format="#,##0.0")
        self.fm("input_percent_int", font_size=11, bold=True, font_color=INK, bg_color="#FFF2CC",
                border=2, border_color=GOLD, align="center", valign="vcenter", num_format='0"%"')
        self.fm("adv", font_size=10, font_color=INK, bg_color="#F2F5F9",
                border=1, border_color=BORDER, align="center", valign="vcenter")
        self.fm("kpi", bold=True, font_size=20, font_color=ACCENT, bg_color=LIGHT2,
                align="center", valign="vcenter", border=1, border_color=BORDER)
        self.fm("kpi_small", bold=True, font_size=16, font_color=ACCENT, bg_color=LIGHT2,
                align="center", valign="vcenter", border=1, border_color=BORDER)
        self.fm("kpi_label", font_size=9, font_color=GRAY, bg_color=LIGHT2,
                align="center", valign="vcenter", border=1, border_color=BORDER)
        self.fm("total_l", bold=True, font_size=10, font_color=WHITE, bg_color=INK2,
                border=1, border_color=INK2, align="left", valign="vcenter")
        self.fm("total_n", bold=True, font_size=10, font_color=WHITE, bg_color=INK2,
                border=1, border_color=INK2, align="right", valign="vcenter", num_format="#,##0")
        self.fm("total_m", bold=True, font_size=10, font_color=WHITE, bg_color=ACCENT_D,
                border=1, border_color=ACCENT_D, align="right", valign="vcenter", num_format="¥#,##0")
        self.fm("box", font_size=10, font_color=INK, bg_color=LIGHT, border=1,
                border_color=BORDER, text_wrap=True, valign="top", indent=1)
        self.fm("box_title", bold=True, font_size=10.5, font_color=WHITE, bg_color=ACCENT,
                indent=1, valign="vcenter")
        self.fm("good", bold=True, font_size=12, font_color=GREEN, bg_color="#E8F5EE",
                align="center", border=1, border_color="#9CCFB4")
        self.fm("warn", bold=True, font_size=12, font_color=ACCENT, bg_color="#FDECEA",
                align="center", border=1, border_color="#F3B5AA")

    def setup(self, ws, title, sub, n=10, widths=None):
        ws.set_tab_color(ACCENT)
        ws.hide_gridlines(2)
        ws.set_landscape(); ws.set_paper(9)
        ws.set_margins(0.3, 0.3, 0.45, 0.65)
        ws.fit_to_pages(1, 0)
        ws.repeat_rows(0, 2)
        ws.merge_range(0, 0, 0, n - 1, title, self.f["band"])
        ws.set_row(0, 34)
        ws.merge_range(1, 0, 1, n - 1, sub, self.f["band_sub"])
        ws.set_row(1, 20)
        ws.merge_range(2, 0, 2, n - 1, "", self.f["accent"])
        ws.set_row(2, 3)
        ws.set_footer("&L九问百目 · OpenLab 资源计算器&C内部资料&R第 &P / &N 页")
        if widths:
            for i, w in enumerate(widths):
                ws.set_column(i, i, w)

    def th(self, ws, r, vals):
        for i, v in enumerate(vals):
            ws.write(r, i, v, self.f["th"])
        ws.set_row(r, 32)


def sheet_cover(b: Book, ws):
    ws.set_tab_color(INK)
    ws.hide_gridlines(2); ws.set_landscape(); ws.set_paper(9)
    ws.set_margins(0.25, 0.25, 0.3, 0.3); ws.fit_to_pages(1, 1)
    for i, w in enumerate([2, 20, 20, 20, 20, 20, 20, 20, 20, 2]):
        ws.set_column(i, i, w)
    for rr in range(0, 8):
        for cc in range(0, 10):
            ws.write_blank(rr, cc, None, b.f["band"])
        ws.set_row(rr, 28)
    ws.merge_range(1, 1, 1, 8, "OpenLab 视频智能分析", b.f["band"])
    ws.merge_range(2, 1, 2, 8, "资源评估 · 交互计算器", b.f["band"])
    ws.merge_range(4, 1, 4, 8, "改黄色格 / 选下拉 → 全表实时重算　|　无宏、无插件，Excel / WPS 直接打开", b.f["band_sub"])
    ws.merge_range(5, 1, 5, 8, "用户 · 并发 · 视频时长 · 摄像头路数 · 加速卡 · LLM 路线 · 预算", b.f["band_sub"])
    ws.merge_range(8, 0, 8, 9, "", b.f["accent"]); ws.set_row(8, 4)

    tiles = [
        ("='01_计算器'!B6", "在线用户（当前）", 30),
        ("='01_计算器'!B32", "峰值并发任务（当前）", R["peak_jobs"]),
        ('=TEXT(\'01_计算器\'!B44,"0.0")&" 万"', "Capex（当前）", f"{R['capex']/1e4:.1f} 万"),
        ('=TEXT(\'01_计算器\'!B46,"0.0")&" 万"', "3 年 TCO（当前）", f"{R['tco_3y']/1e4:.1f} 万"),
    ]
    starts = [1, 3, 5, 7]
    for (formula, lab, cached), c in zip(tiles, starts):
        ws.merge_range(11, c, 13, c + 1, "", b.f["kpi"])
        ws.write_formula(11, c, formula, b.f["kpi"], cached)
        ws.merge_range(14, c, 14, c + 1, lab, b.f["kpi_label"])
        for rr in (11, 12, 13): ws.set_row(rr, 30)
    ws.set_row(14, 20)

    ws.merge_range(17, 1, 17, 8, "这是什么", b.f["box_title"]); ws.set_row(17, 24)
    ws.merge_range(18, 1, 22, 8,
                   "一个给 OpenLab 演示环境用的资源与预算估算器：输入用户数、每人每天分析几次、视频多长、接几路摄像头，"
                   "自动算出需要几台 Worker、多少 vCPU/内存、几张 300I Duo、多少存储、LLM 峰值吞吐与 3 年预算。\n"
                   "默认打开是“30 用户演示版”：约 2 台 Worker + 2 张卡 + 云 LLM；上方 KPI 会随 01 页选择实时刷新。"
                   "例如把用户调到 50、保留 90 天，capex 约 47 万；不是原生产方案的 69.7 万。", b.f["box"])
    for rr in range(18, 23): ws.set_row(rr, 30)

    ws.merge_range(25, 1, 25, 8, "怎么用（3 步）", b.f["box_title"]); ws.set_row(25, 24)
    steps = [
        "① 打开「01_计算器」，只改黄色单元格：用户数、分析次数、视频时长、摄像头路数、片段数。",
        "② 灰色“高级参数”一般不用动；需要换路线时，改「加速卡」「LLM 模式」「高可用」三个下拉。",
        "③ 看右侧 6 个 KPI 和下方明细；「02_预算参考」有三档现成方案，「03_成本明细」是逐项报价。",
    ]
    for i, t in enumerate(steps):
        ws.merge_range(26 + i, 1, 26 + i, 8, t, b.f["body"]); ws.set_row(26 + i, 26)

    ws.merge_range(31, 1, 31, 8,
                   "说明：Excel 原生滑块需要 VBA 宏，企业/OpenLab 环境常被安全策略拦截；本表刻意用“黄色输入格 + 下拉”实现同样效果，"
                   "改完立即重算，兼容 Excel 2016+ / WPS。", b.f["note"])
    ws.set_row(31, 34)


def sheet_calc(b: Book, ws):
    widths = [20, 14, 7, 40, 12, 12, 12, 12, 12, 12]
    b.setup(ws, "01 · 资源计算器", "所有黄色格都是下拉选项，点选即可，不用输入；灰色是高级参数；改完立即重算。", 10, widths)

    ws.merge_range(4, 0, 4, 3, "A. 输入（黄色可改）", b.f["h2"])
    inputs = [
        (5, "用户数", 30, "人", "OpenLab 演示账号数"),
        (6, "同时在线比例", 60, "%", "峰值时有多少用户同时操作（下拉）"),
        (7, "每人每日分析次数", 3, "次", "上传/回放分析的平均次数"),
        (8, "平均视频时长", 3, "分钟", "用户上传视频的平均长度"),
        (9, "摄像头路数", 4, "路", "接入的固定摄像头数量"),
        (10, "每路每日分析片段", 1, "段", "每路每天送检的片段数（演示建议 1）"),
        (11, "单段摄像头时长", 5, "分钟", "每段片段长度"),
        (12, "加速卡模式", "300I Duo", "—", "300I Duo / 纯 CPU"),
        (13, "LLM 模式", "华为云 MaaS", "—", "华为云 MaaS / 本地 910B"),
        (14, "高可用", "否", "—", "是=API/DB 双活 + Worker 冗余；演示建议否"),
        (15, "复用 OpenLab 网络/机柜", "是", "—", "是=不重复买交换机/防火墙/机柜"),
        (16, "热存储保留", 30, "天", "30/60/90/180 天（下拉）"),
    ]
    for r, lab, val, unit, note in inputs:
        ws.write(r, 0, lab, b.f["td"])
        if r == 6:
            ws.write_number(r, 1, val, b.f["input_percent_int"])
        elif isinstance(val, (int, float)):
            ws.write_number(r, 1, val, b.f["input"])
        else:
            ws.write(r, 1, val, b.f["input"])
        ws.write(r, 2, unit, b.f["td_c"])
        ws.write(r, 3, note, b.f["td"])
        ws.set_row(r, 24)

    ws.data_validation("B6", {"validate": "list", "source": [10, 15, 20, 30, 40, 50, 75, 100]})
    ws.data_validation("B7", {"validate": "list", "source": [40, 50, 60, 70, 80]})
    ws.data_validation("B8", {"validate": "list", "source": [1, 2, 3, 4, 5, 6]})
    ws.data_validation("B9", {"validate": "list", "source": [1, 2, 3, 5, 10, 15, 30]})
    ws.data_validation("B10", {"validate": "list", "source": [0, 2, 4, 8, 12, 16, 20, 32, 50]})
    ws.data_validation("B11", {"validate": "list", "source": [1, 2, 4, 6, 8]})
    ws.data_validation("B12", {"validate": "list", "source": [1, 2, 3, 5, 10, 15]})
    ws.data_validation("B13", {"validate": "list", "source": ["300I Duo", "纯 CPU"]})
    ws.data_validation("B14", {"validate": "list", "source": ["华为云 MaaS", "本地 910B"]})
    ws.data_validation("B15", {"validate": "list", "source": ["是", "否"]})
    ws.data_validation("B16", {"validate": "list", "source": ["是", "否"]})
    ws.data_validation("B17", {"validate": "list", "source": [30, 60, 90, 180]})
    ws.data_validation("B19", {"validate": "list", "source": [1.5, 2, 2.5, 3, 4]})
    ws.data_validation("B20", {"validate": "list", "source": [15, 25, 35, 45]})
    ws.data_validation("B21", {"validate": "list", "source": [1.2, 1.4, 1.6, 1.8, 2.0]})
    ws.data_validation("B22", {"validate": "list", "source": [2, 4, 8]})
    ws.data_validation("B23", {"validate": "list", "source": [8, 12, 24]})
    ws.data_validation("B24", {"validate": "list", "source": [0, 20, 30, 50]})

    # KPI tiles
    tiles = [
        (5, 0, "B6", "在线用户（人）", False),
        (5, 1, "B32", "峰值同时分析（个）", False),
        (8, 0, "B34", "Worker 节点（台）", False),
        (8, 1, "B35", "总 vCPU（核）", False),
        (11, 0, "B37", "加速卡（张）", False),
        (11, 1, "B46", "3 年 TCO（万元）", True),
    ]
    kpi_vals = {"B6": 30, "B32": R["peak_jobs"], "B34": R["workers_total"],
                "B35": R["total_vcpu"], "B37": R["cards"], "B46": round(R["tco_3y"] / 1e4, 1)}
    for row, col, ref, lab, small in tiles:
        c1 = 4 + col * 3
        c2 = c1 + 2
        ws.merge_range(row, c1, row + 1, c2, "", b.f["kpi_small" if small else "kpi"])
        ws.write_formula(row, c1, f"={ref}", b.f["kpi_small" if small else "kpi"], kpi_vals[ref])
        ws.merge_range(row + 2, c1, row + 2, c2, lab, b.f["kpi_label"])
        for rr in (row, row + 1): ws.set_row(rr, 26)
        ws.set_row(row + 2, 20)

    # advanced
    ws.merge_range(17, 0, 17, 3, "B. 高级参数（一般不用改）", b.f["h2"])
    adv = [
        (18, "处理倍率（墙钟/视频时长）", 2.5, "倍", "下拉：1.5 / 2 / 2.5 / 3 / 4"),
        (19, "高峰小时占比", 25, "%", "下拉：15 / 25 / 35 / 45%"),
        (20, "峰值系数", 1.6, "×", "下拉：1.2 / 1.4 / 1.6 / 1.8 / 2.0"),
        (21, "云输入单价", 4, "元/百万", "下拉：2 / 4 / 8"),
        (22, "云输出单价", 12, "元/百万", "下拉：8 / 12 / 24"),
        (23, "已有硬件抵扣", 0, "%", "下拉：0 / 20 / 30 / 50%"),
    ]
    for r, lab, val, unit, note in adv:
        ws.write(r, 0, lab, b.f["td"])
        if r in (19, 23):
            ws.write_number(r, 1, val, b.f["input_percent_int"])
        else:
            ws.write_number(r, 1, val, b.f["input_num"])
        ws.write(r, 2, unit, b.f["td_c"])
        ws.write(r, 3, note, b.f["td"])
        ws.set_row(r, 22)

    # detail
    ws.merge_range(25, 0, 25, 3, "C. 测算结果（公式自动算）", b.f["h2"])
    detail = [
        (26, "每日分析任务", "=B6*B8+B10*B11", "个", "用户上传 + 摄像头片段", R["daily_jobs"]),
        (27, "每日视频分钟", "=B6*B8*B9+B10*B11*B12", "分钟", "所有待分析视频总时长", R["daily_video_min"]),
        (28, "平均单任务时长", "=B28/B27", "分钟", "", R["avg_video_min"]),
        (29, "平均处理时长", "=B29*B19+1", "分钟", "视频时长 × 处理倍率 + 固定开销", R["avg_proc_min"]),
        (30, "高峰小时任务数", "=B27*B20/100", "个/小时", "", R["peak_jobs_hour"]),
        (31, "峰值同时分析", "=MAX(1,ROUNDUP(B31*B30/60*B21,0))", "个", "Little's law × 峰值系数", R["peak_jobs"]),
        (32, "同时对话回合", "=MAX(1,ROUNDUP(B6*B7/100*0.2,0))", "个", "20% 活跃用户同时对话", R["chat_concurrent"]),
        (33, "Worker 节点", '=ROUNDUP(B32/IF(B13="300I Duo",4,3),0)+IF(B15="是",1,0)', "台", "4 槽/台（卡）或 3 槽/台（CPU）", R["workers_total"]),
        (34, "总 vCPU", '=IF(B15="是",2,1)*8+B34*32+IF(B15="是",2,1)*8+8+4', "核", "含 API/DB/存储/管理", R["total_vcpu"]),
        (35, "总内存", '=IF(B15="是",2,1)*32+B34*128+IF(B15="是",2,1)*32+64+16', "GB", "", R["total_ram"]),
        (36, "加速卡", '=IF(B13="300I Duo",B34,0)', "张", "每台 Worker 1 张", R["cards"]),
        (37, "热存储申请", "=ROUNDUP(((B28*36/1024+B6*0.1)*B17*1.5/1024)*1.2/4,0)*4", "TB", "含 1.5× 峰值 + 1.2× 开销", R["hot_request_tb"]),
        (38, "每日输入 token", "=(B28*50000+B6*360000)/1000000", "M", "分析 50k/分钟 + 对话 360k/人/日", R["daily_tokens_in"] / 1e6),
        (39, "每日输出 token", "=(B28*1200+B6*24000)/1000000", "M", "", R["daily_tokens_out"] / 1e6),
        (40, "LLM 峰值输入", "=B39*1000000*B20/100/3600*B21*1.1", "tok/s", "高峰平均 × 1.6 × 1.1 突发", R["peak_tps_in"]),
        (41, "LLM 设计输入", "=ROUNDUP(MAX(6500,B41*1.2)/500,0)*500", "tok/s", "工程下限 6,500；含 1.2× 余量", R["design_tps_in"]),
        (42, "月度云 token 费", "=B39*30*B22+B40*30*B23", "元/月", "M token × 单价", R["monthly_cloud"]),
        (43, "Capex", "='03_成本明细'!F23/10000", "万元", "含 10% 预备费与硬件抵扣", R["capex"] / 1e4),
        (44, "月度 Opex", "='03_成本明细'!E29/10000", "万元", "电费 + 维保 + 云 token", R["opex_month"] / 1e4),
        (45, "3 年 TCO", "=B44+B45*36", "万元", "Capex + 36 个月 Opex", R["tco_3y"] / 1e4),
    ]
    for r, lab, formula, unit, note, val in detail:
        ws.write(r, 0, lab, b.f["td"])
        ws.write_formula(r, 1, formula, b.f["num1"], val)
        ws.write(r, 2, unit, b.f["td_c"])
        ws.write(r, 3, note, b.f["td"])
        ws.set_row(r, 22)

    # 调用次数与 TPM 推导（右侧 F:J，E 留空做间隔）
    ws.merge_range(26, 5, 26, 9, "调用次数与 TPM（推导）", b.f["h2"])
    box = [
        (27, "每日调用次数", "=B28*30+B6*20*2.5", 10200),
        (28, "平均 token/次", "=(B39+B40)*1000000/G28", 2585),
        (29, "峰值调用/分钟", "=G28*(B20/100)/60*B21", 68),
        (30, "峰值 TPM", "=B41*60", 185520),
        (31, "设计 TPM", "=B42*60", 390000),
        (32, "申请 TPM", "=ROUNDUP(MAX(G32*1.2,3000000)/100000,0)*100000", 3000000),
    ]
    for r, lab, formula, val in box:
        ws.write(r, 5, lab, b.f["td"])
        ws.merge_range(r, 6, r, 9, "", b.f["num"])
        ws.write_formula(r, 6, formula, b.f["num"], val)
        ws.set_row(r, 22)
    ws.write(33, 5, "上下文 / 单请求", b.f["td"])
    ws.merge_range(33, 6, 33, 9, "1M / 200K", b.f["td"])
    ws.set_row(33, 22)
    ws.write(34, 5, "并发 / RPM", b.f["td"])
    ws.merge_range(34, 6, 34, 9, "40 / 300", b.f["td"])
    ws.set_row(34, 22)
    ws.merge_range(36, 5, 37, 9,
                   "50 帧≈200K/请求；40 并发按 8 个深上下文(200K)+32 个典型(30K) 在 60s 内完成 ≈2.56M TPM，取 3M；若 40 个全 200K 则需 8M TPM。",
                   b.f["note"])
    ws.set_row(36, 26); ws.set_row(37, 26)

    ws.merge_range(46, 0, 46, 9, "D. 预算判断", b.f["h2"])
    ws.merge_range(47, 0, 47, 9, "", b.f["good"])
    ws.write_formula(47, 0,
                     '=IF(B44>80,"偏高：建议减少用户/摄像头，或切换纯 CPU、复用现有硬件",IF(B43<20,"偏低：峰值可能排队，建议至少 2 台 Worker","合理：适合 OpenLab 演示平台"))',
                     b.f["good"], "合理：适合 OpenLab 演示平台")
    ws.set_row(47, 34)

    ws.set_h_pagebreaks([49])
    ws.merge_range(49, 0, 49, 9, "E. 资源需求汇总（按当前选择生成，不逐台列型号）", b.f["h2"])
    ws.write(50, 0, "资源类别", b.f["th"])
    ws.write(50, 1, "数量", b.f["th"])
    ws.write(50, 2, "单位", b.f["th"])
    ws.write(50, 3, "规格 / 说明", b.f["th"])
    ws.merge_range(50, 4, 50, 9, "怎么用", b.f["th"])
    ws.set_row(50, 30)

    rows = [
        ("通用计算（容器化）", "1 套", None, '="共 "&B35&" vCPU / "&B36&" GB；Worker "&B34&" 台"',
         f"共 {R['total_vcpu']} vCPU / {R['total_ram']} GB；Worker {R['workers_total']} 台",
         "优先复用现有服务器；按 vCPU/内存分配，不必按型号买整机"),
        ("AI 加速", "=B37", R["cards"], "Atlas 300I Duo 96GB（2×310P）",
         "Atlas 300I Duo 96GB（2×310P）", "每台 Worker 1 张；已有卡可抵扣"),
        ("存储", "=B38", R["hot_request_tb"], "冷归档约 4TB（备份 NAS）",
         "冷归档约 4TB（备份 NAS）", "30 天热保留；已有存储可复用"),
        ("LLM 配额", "1 套", None,
         '=IF(B14="华为云 MaaS","MaaS 3M TPM / 40 并发 / 1M / 200K","4×Atlas 800I A2 + 200GE + 配电")',
         "MaaS 3M TPM / 40 并发 / 1M / 200K" if DEFAULT["llm_mode"] == "华为云 MaaS" else "4×Atlas 800I A2 + 200GE + 配电",
         "按 token 计费；本地模式才买 4×Atlas 800I A2"),
        ("网络/机柜", "复用", None, "10GbE 内网 + 1Gbps 出口 + 42U 机柜",
         "10GbE 内网 + 1Gbps 出口 + 42U 机柜", "OpenLab 现有设施；没有才计入采购"),
    ]
    for i, (name, qty, qval, spec, spec_val, note) in enumerate(rows):
        r = 51 + i
        ws.write(r, 0, name, b.f["td"])
        if isinstance(qty, str) and qty.startswith("="):
            ws.write_formula(r, 1, qty, b.f["num"], qval)
        else:
            ws.write(r, 1, qty, b.f["td_c"])
        if isinstance(spec, str) and spec.startswith("="):
            ws.write_formula(r, 3, spec, b.f["td"], spec_val)
        else:
            ws.write(r, 3, spec, b.f["td"])
        ws.write(r, 2, "张" if name == "AI 加速" else ("TB" if name == "存储" else ""), b.f["td_c"])
        ws.merge_range(r, 4, r, 9, note, b.f["td"])
        ws.set_row(r, 24)

    ws.write(56, 0, "合计", b.f["total_l"])
    ws.write(56, 1, "", b.f["total_l"])
    ws.write(56, 2, "", b.f["total_l"])
    ws.write_formula(56, 3, '="vCPU "&B35&" / 内存 "&B36&"G / 卡 "&B37&" / 热存储 "&B38&"T"',
                     b.f["total_l"], f"vCPU {R['total_vcpu']} / 内存 {R['total_ram']}G / 卡 {R['cards']} / 热存储 {R['hot_request_tb']}T")
    ws.merge_range(56, 4, 56, 9, f"Capex {R['capex']/1e4:.1f} 万元 / 3 年 TCO {R['tco_3y']/1e4:.1f} 万元", b.f["total_l"])
    ws.set_row(56, 30)

    ws.merge_range(58, 0, 59, 9,
                   "OpenLab 已有多台服务器时：按上表总量分配，不必按 03 全量采购。37.1 万是“全部新购”的上限；"
                   "实际增量通常只有 300I Duo 卡 + 存储/网络。把 01 页“已有硬件抵扣”调到 50–80% 可快速看缺口。",
                   b.f["box"])
    ws.set_row(58, 28); ws.set_row(59, 28)

    ws.merge_range(61, 0, 61, 9, "已有服务器时怎么算（OpenLab 常见）", b.f["h2"])
    ws.merge_range(62, 0, 64, 9,
                   "若现有服务器已提供 ≥92 vCPU / 400GB / 4TB 和 2 个 PCIe 槽：新增只需 2 张 300I Duo（约 5 万，含预备费 5.5 万）+ MaaS token；"
                   "3 年 TCO 约 19 万（不含约 15 万模型适配）。若卡也已有，增量接近 0，只剩云 token 与少量存储。"
                   "37.1 万是“全部新购”的上限，不是已有服务器场景的必花金额。", b.f["box"])
    for rr in (62, 63, 64): ws.set_row(rr, 28)
    return ws
    return ws

def sheet_budget(b: Book, ws):
    widths = [24, 14, 14, 14, 14, 14, 14, 14, 14, 30]
    b.setup(ws, "02 · 预算参考", "上方“当前配置”实时联动 01 页；下方三档是固定示例，便于对比。", 10, widths)

    ws.merge_range(4, 0, 4, 9, "A. 当前配置（随 01 页下拉实时联动）", b.f["h2"])
    ws.write(5, 0, "指标", b.f["th"])
    ws.write(5, 1, "数值", b.f["th"])
    ws.write(5, 2, "说明", b.f["th"])
    ws.set_row(5, 30)
    current = [
        (6, "用户数", "='01_计算器'!B6", DEFAULT["users"], "人"),
        (7, "每日分析任务", "='01_计算器'!B27", R["daily_jobs"], "个"),
        (8, "峰值同时分析", "='01_计算器'!B32", R["peak_jobs"], "个"),
        (9, "Worker 节点", "='01_计算器'!B34", R["workers_total"], "台"),
        (10, "加速卡", "='01_计算器'!B37", R["cards"], "张"),
        (11, "热存储申请", "='01_计算器'!B38", R["hot_request_tb"], "TB"),
        (12, "Capex", "='01_计算器'!B44", R["capex"] / 1e4, "万元"),
        (13, "3 年 TCO", "='01_计算器'!B46", R["tco_3y"] / 1e4, "万元"),
    ]
    for r, lab, formula, val, unit in current:
        ws.write(r, 0, lab, b.f["td"])
        ws.write_formula(r, 1, formula, b.f["num1"] if unit == "万元" else b.f["num"], val)
        ws.write(r, 2, unit, b.f["td_c"])
        ws.set_row(r, 24)

    ws.merge_range(15, 0, 15, 9, "B. 三档参考（固定示例，不随 01 页变）", b.f["h2"])
    b.th(ws, 16, ["档位", "用户", "分析次数", "摄像头", "峰值并发", "Worker", "卡", "Capex", "3 年 TCO", "适用"])
    tiers = [("极简演示", "极简演示", "20 人以内、4 路摄像头、只做功能验证"),
             ("推荐演示", "推荐演示", "30 人、4 路、演示/演练主推"),
             ("标准 50", "标准 50", "50 人、4 路、保留 90 天")]
    for i, (label, key, fit) in enumerate(tiers):
        r = calc(TIERS[key])
        p = TIERS[key]
        vals = [label, p["users"], p["analyses_per_user"], p["cameras"], r["peak_jobs"],
                r["workers_total"], r["cards"], round(r["capex"] / 1e4, 1), round(r["tco_3y"] / 1e4, 1), fit]
        for j, v in enumerate(vals):
            f = b.f["td"] if j == 0 else (b.f["td_c"] if j in (1, 2, 3, 4, 5, 6) else b.f["num1"])
            if key == "推荐演示":
                f = b.f["td_alt"] if j in (0, 9) else (b.f["td_c_alt"] if j in (1, 2, 3, 4, 5, 6) else b.f["num1_alt"])
            ws.write(17 + i, j, v, f)
        ws.set_row(17 + i, 28)

    ws.merge_range(21, 0, 21, 9, "C. 为什么默认是 37 万，而不是 69.7 万？", b.f["h2"])
    text = ("69.7 万是“50 用户 + 高可用 + 新建网络/机柜 + 90 天保留”的生产口径；"
            "OpenLab 演示默认“30 用户 + 无高可用 + 复用网络/机柜 + 30 天保留”，所以 capex 37.1 万。"
            "把 01 页用户改成 50、保留改 90 天，上方“当前配置”会立即变成约 47.3 万/90.3 万；"
            "再加 API/DB 双活和新建机柜，才会回到 69.7 万。")
    ws.merge_range(22, 0, 24, 9, text, b.f["box"])
    for rr in (22, 23, 24): ws.set_row(rr, 28)

    ws.merge_range(26, 0, 26, 9, "D. 当前配置 vs 三档参考（图表随 01 页联动）", b.f["h2"])
    b.th(ws, 27, ["方案", "Capex（万元）", "3 年 TCO（万元）", "", "", "", "", "", "", ""])
    rows = [
        ("当前配置", "='01_计算器'!B44", "='01_计算器'!B46", R["capex"] / 1e4, R["tco_3y"] / 1e4),
    ]
    for i, key in enumerate(("极简演示", "推荐演示", "标准 50")):
        r = calc(TIERS[key])
        rows.append((key, None, None, r["capex"] / 1e4, r["tco_3y"] / 1e4))
    for i, (name, f1, f2, v1, v2) in enumerate(rows):
        r = 28 + i
        ws.write(r, 0, name, b.f["td"])
        if f1:
            ws.write_formula(r, 1, f1, b.f["num1"], v1)
            ws.write_formula(r, 2, f2, b.f["num1"], v2)
        else:
            ws.write_number(r, 1, round(v1, 1), b.f["num1"])
            ws.write_number(r, 2, round(v2, 1), b.f["num1"])
        ws.merge_range(r, 3, r, 9, "", b.f["td"])
        ws.set_row(r, 24)

    chart = b.wb.add_chart({"type": "column"})
    chart.add_series({"name": "Capex（万元）", "categories": "='02_预算参考'!$A$29:$A$32",
                      "values": "='02_预算参考'!$B$29:$B$32", "fill": {"color": INK}})
    chart.add_series({"name": "3 年 TCO（万元）", "categories": "='02_预算参考'!$A$29:$A$32",
                      "values": "='02_预算参考'!$C$29:$C$32", "fill": {"color": ACCENT}})
    chart.set_title({"name": "当前配置与三档参考（万元）", "name_font": {"name": FONT, "size": 12, "bold": True}})
    chart.set_y_axis({"num_format": "0", "name": "万元"})
    chart.set_size({"width": 680, "height": 260})
    chart.set_legend({"position": "bottom", "font": {"name": FONT, "size": 9}})
    ws.insert_chart(33, 0, chart, {"x_offset": 4, "y_offset": 4})
    return ws

def sheet_bom(b: Book, ws):
    widths = [10, 22, 30, 9, 13, 13, 9, 34]
    b.setup(ws, "03 · 成本明细", "逐项报价：数量随 01 页自动变；单价可改（黄色）。", 8, widths)

    ha = DEFAULT["ha_mode"] == "是"
    local = DEFAULT["llm_mode"] == "本地 910B"
    reuse = DEFAULT["infra_mode"] == "复用现有网络/机柜"
    storage_price = 55000 if R["hot_request_tb"] <= 8 else 78000
    backup_q = 1 if ha else 0
    switch_q = 0 if reuse else (2 if ha else 1)
    firewall_q = 0 if reuse else 1
    rack_q = 0 if reuse else 1
    atlas_q = 4 if local else 0
    ge_q = 1 if local else 0
    power_q = 1 if local else 0

    items = [
        ("计算", "API/Web 节点", "8 vCPU / 32GB / 2×480GB", R["api_nodes"], 28000, 0.35,
         '=IF(\'01_计算器\'!B15="是",2,1)', "双活可选"),
        ("计算", "CV Worker 节点", "32 vCPU / 128GB / 2TB NVMe", R["workers_total"], 68000, 0.85,
         "='01_计算器'!B34", "4 槽/卡，3 槽/CPU"),
        ("AI", "Atlas 300I Duo", "2×310P / 96GB / 150W", R["cards"], 25000, 0.15,
         "='01_计算器'!B37", "每 Worker 1 张"),
        ("数据", "数据库节点", "8 vCPU / 32GB / 2×960GB", R["db_nodes"], 32000, 0.35,
         '=IF(\'01_计算器\'!B15="是",2,1)', "PostgreSQL 主备"),
        ("存储", "对象存储节点", "8 vCPU / 64GB / RAID6", 1, "=IF('01_计算器'!B38<=8,55000,78000)", 0.55,
         "1", "按热区 ≤8TB 选小配"),
        ("存储", "备份 NAS", "冷归档", backup_q, 38000, 0.25,
         '=IF(\'01_计算器\'!B15="是",1,0)', "高可用才配"),
        ("运维", "管理/监控节点", "4 vCPU / 16GB", 1, 16000, 0.20,
         "1", "Prometheus/Grafana"),
        ("网络", "10GbE 交换机", "24×10GbE", switch_q, 18000, 0.15,
         '=IF(\'01_计算器\'!B16="是",0,IF(\'01_计算器\'!B15="是",2,1))', "复用则 0"),
        ("网络", "防火墙/路由器", "1Gbps / VPN", firewall_q, 22000, 0.10,
         '=IF(\'01_计算器\'!B16="是",0,1)', "复用则 0"),
        ("机房", "机柜/PDU/UPS", "42U / 8kW", rack_q, 45000, 0.05,
         '=IF(\'01_计算器\'!B16="是",0,1)', "复用则 0"),
        ("LLM", "Atlas 800I A2", "8×910B 64GB / 512GB", atlas_q, 700000, 8.0,
         '=IF(\'01_计算器\'!B14="本地 910B",4,0)', "本地 LLM 才配"),
        ("网络", "200GE 交换机", "32×200GE", ge_q, 150000, 0.60,
         '=IF(\'01_计算器\'!B14="本地 910B",1,0)', "本地 LLM 才配"),
        ("LLM", "LLM 网关", "4 vCPU / 16GB", 1, 20000, 0.15,
         "1", "限流/重试/密钥"),
        ("机房", "配电/制冷扩容", "新增 32kW", power_q, 250000, 0.0,
         '=IF(\'01_计算器\'!B14="本地 910B",1,0)', "本地 LLM 才配"),
    ]
    b.th(ws, 5, ["类别", "资源项", "规格", "数量", "单价（元）", "金额（元）", "功耗 kW", "备注"])
    amounts = []
    for i, (cat, name, spec, qty, price, kw, qformula, note) in enumerate(items):
        r = 6 + i
        price_val = storage_price if isinstance(price, str) else price
        amt = qty * price_val
        amounts.append(amt)
        ws.write(r, 0, cat, b.f["td_c"])
        ws.write(r, 1, name, b.f["td"])
        ws.write(r, 2, spec, b.f["td"])
        ws.write_formula(r, 3, qformula, b.f["num"], qty)
        if isinstance(price, str):
            ws.write_formula(r, 4, price, b.f["num"], price_val)
        else:
            ws.write_number(r, 4, price, b.f["num"])
        ws.write_formula(r, 5, f"=D{r+1}*E{r+1}", b.f["num"], amt)
        ws.write_number(r, 6, kw, b.f["num1"])
        ws.write(r, 7, note, b.f["td"])
        ws.set_row(r, 24)

    subtotal = sum(amounts)
    contingency = subtotal * 0.10
    total = (subtotal + contingency) * (1 - DEFAULT["existing_discount"])
    ws.merge_range(20, 0, 20, 4, "Capex 小计", b.f["total_l"])
    ws.write_formula(20, 5, "=SUM(F7:F20)", b.f["total_n"], subtotal)
    ws.merge_range(20, 6, 20, 7, "", b.f["total_l"])
    ws.merge_range(21, 0, 21, 4, "预备费 10%", b.f["td"])
    ws.write_formula(21, 5, "=F21*0.1", b.f["num"], contingency)
    ws.write(21, 6, "", b.f["td"]); ws.write(21, 7, "价格/配置浮动", b.f["td"])
    ws.merge_range(22, 0, 22, 4, "Capex 合计（含硬件抵扣）", b.f["total_l"])
    ws.write_formula(22, 5, "=(F21+F22)*(1-'01_计算器'!B24/100)", b.f["total_m"], total)
    ws.merge_range(22, 6, 22, 7, "元", b.f["total_l"])

    power = sum(it[3] * it[5] for it in items)
    electricity = power * 1.5 * 720 * 0.8
    maintenance = total * 0.06 / 12
    cloud = 0 if local else R["monthly_cloud"]
    opex = electricity + maintenance + cloud

    ws.merge_range(24, 0, 24, 7, "月度 Opex", b.f["h2"])
    rows = [
        (25, "电费", "=SUMPRODUCT(D7:D20,G7:G20)*1.5*720*0.8", "PUE 1.5，0.8 元/kWh", electricity),
        (26, "维保", "=F23*0.06/12", "按 capex 6%/年", maintenance),
        (27, "云 token 费", '=IF(\'01_计算器\'!B14="华为云 MaaS",\'01_计算器\'!B43,0)', "MaaS 模式才有", cloud),
        (28, "月度 Opex 合计", "=E26+E27+E28", "电费 + 维保 + 云", opex),
    ]
    for r, lab, formula, note, val in rows:
        is_total = lab.startswith("月度")
        ws.merge_range(r, 0, r, 3, lab, b.f["total_l"] if is_total else b.f["td"])
        ws.write_formula(r, 4, formula, b.f["total_n"] if is_total else b.f["num"], val)
        ws.merge_range(r, 5, r, 7, note, b.f["total_l"] if is_total else b.f["td"])
        ws.set_row(r, 24)

    ws.merge_range(30, 0, 30, 7, "Capex 构成（分类汇总）", b.f["h2"])
    b.th(ws, 31, ["类别", "金额（元）", "", "", "", "", "", ""])
    cats = ["计算", "AI", "存储", "网络", "机房", "LLM"]
    for i, c in enumerate(cats):
        val = sum(amt for it, amt in zip(items, amounts) if it[0] == c)
        ws.write(32 + i, 0, c, b.f["td"])
        ws.write_formula(32 + i, 1, f'=SUMIF($A$7:$A$20,"{c}",$F$7:$F$20)', b.f["num"], val)
        ws.merge_range(32 + i, 2, 32 + i, 7, "", b.f["td"])
        ws.set_row(32 + i, 22)

    ws.merge_range(39, 0, 39, 7,
                   "注：单价为 2026-11 公开成交/挂牌量级，含税/折扣需商务确认；改黄色单价，Capex/TCO 会同步重算。",
                   b.f["note"])
    ws.set_row(39, 30)
    return ws

def sheet_help(b: Book, ws):
    widths = [22, 30, 60]
    b.setup(ws, "04 · 说明与假设", "这是演示平台计算器，不是生产 SLA 承诺；关键假设都写在下面。", 3, widths)

    ws.merge_range(4, 0, 4, 2, "1. 输入怎么理解", b.f["h2"])
    rows = [
        ("用户数", "OpenLab 演示账号数", "不是 50 路视频；50 用户按“在线/操作”换算成峰值任务"),
        ("同时在线比例", "峰值时正在操作的用户比例", "默认 60%；挂机用户不产生分析任务"),
        ("每人每日分析次数", "上传/回放分析的平均次数", "演示建议 2–3 次，生产可到 4–6 次"),
        ("平均视频时长", "用户视频的平均长度", "演示 2–3 分钟；长视频会显著推高 CPU 与 token"),
        ("摄像头路数", "接入的固定摄像头数", "只算“送检片段”，不是 7×24 全量解码"),
        ("每路每日分析片段", "每路每天送检几段", "演示建议 1 段；20 路 × 6 段会接近生产负载"),
        ("加速卡模式", "300I Duo / 纯 CPU", "卡卸载检测；纯 CPU 多 1 台节点、少 3 张卡"),
        ("LLM 模式", "MaaS / 本地 910B", "MaaS 按 token；本地要 4×Atlas 800I A2，capex 约 +280 万"),
        ("高可用", "API/DB 双活 + Worker 冗余", "演示建议“否”；生产建议“是”"),
        ("复用网络/机柜", "OpenLab 已有交换机/防火墙/机柜", "演示建议“是”；可省约 10 万"),
        ("热存储保留", "在线保留天数", "演示 30 天；生产 90 天"),
    ]
    for i, (a, bcol, c) in enumerate(rows):
        ws.write(5 + i, 0, a, b.f["td"])
        ws.write(5 + i, 1, bcol, b.f["td"])
        ws.write(5 + i, 2, c, b.f["td"])
        ws.set_row(5 + i, 32)

    ws.merge_range(17, 0, 17, 2, "2. 计算口径（关键公式）", b.f["h2"])
    formulas = [
        ("每日任务", "用户数×次数 + 摄像头×片段数"),
        ("峰值并发", "每日任务×高峰占比×处理时长/60×峰值系数"),
        ("处理时长", "视频时长×处理倍率 + 1 分钟"),
        ("Worker", "峰值并发 ÷ 每台槽位（卡 4 / CPU 3），向上取整"),
        ("存储", "每日视频分钟×36MB + 用户对话 0.1GB/人，×保留×1.5×1.2"),
        ("LLM", "分析 50k token/视频分钟 + 对话 360k/人/日；峰值×1.6×1.1"),
        ("预算", "BOM 小计×1.1（预备费）×（1−已有硬件抵扣）；3 年 TCO=capex+opex×36"),
    ]
    for i, (a, c) in enumerate(formulas):
        ws.write(18 + i, 0, a, b.f["td"])
        ws.merge_range(18 + i, 1, 18 + i, 2, c, b.f["td"])
        ws.set_row(18 + i, 26)

    ws.merge_range(26, 0, 26, 2, "3. 为什么没有“滑块”", b.f["h2"])
    ws.merge_range(27, 0, 29, 2,
                   "Excel 原生滑块/旋钮/按钮需要 VBA 宏或窗体控件，OpenLab/企业安全策略经常拦截宏，文件可能被禁用。"
                   "本表把所有输入都做成“下拉选项”（用户数、时长、摄像头、卡型、LLM 路线、高低配置等），"
                   "点一下即可，不需要输入；改完立即重算。若确实要拖拽滑块，可另做 .xlsm 演示版，但正式环境不建议。", b.f["box"])
    for rr in (27, 28, 29): ws.set_row(rr, 30)

    ws.merge_range(31, 0, 31, 2, "4. 证据与边界", b.f["h2"])
    notes = [
        "实测锚点来自仓库真实运行产物：42.58s 路口全流程 507s（P3/P4 占 86%）、5 次调用 9,758 token；长视频 468s 约 879–1,246s。",
        "300I Duo 的 YOLOX-S 吞吐无官方 benchmark；本表按 300 fps/卡保守估算，需 POC 实测。",
        "552B 在 910B 上的 prefill/decode 无公开基准；本表按 8,000 tok/s（4 节点）估算，需 POC。",
        "华为云 MaaS 当前在售 V4-Flash 284B；V4.1 Flash 552B 预计 2027 上架，token 价按官方价 1.5–2× 估算。",
        "所有价格是 2026-11 公开量级，含税/折扣/维保需商务确认；本表是演示平台预算，不是生产 SLA 承诺。",
        "OpenLab 已有多台服务器时：按 01 页总量（vCPU/内存/卡/存储）分配，capex 只算缺口；37.1 万是全部新购的上限。",
    ]
    for i, t in enumerate(notes):
        ws.merge_range(32 + i, 0, 32 + i, 2, "• " + t, b.f["body"])
        ws.set_row(32 + i, 34)

    ws.merge_range(38, 0, 38, 2,
                   "版本 V2.0 · 2026-11-10 · 配套评估表：OpenLab_50并发资源评估与申请_v1.1。",
                   b.f["note"])


def sheet_logic(b: Book, ws):
    widths = [6, 24, 22, 26, 12, 8, 46]
    b.setup(ws, "05 · 计算逻辑", "每一步的公式、当前值、为什么；改 01 页后“当前值”会同步变。", 7, widths)

    ws.merge_range(4, 0, 4, 6, "A. 公式清单（从输入到预算）", b.f["h2"])
    b.th(ws, 5, ["#", "计算项", "公式（可读）", "Excel 公式", "当前值", "单位", "说明"])
    rows = [
        ("1", "每日分析任务", "用户数×每人次数 + 摄像头×片段数", "=B6*B8+B10*B11", R["daily_jobs"], "个", "用户上传 + 摄像头送检"),
        ("2", "每日视频分钟", "用户任务×时长 + 摄像任务×片段时长", "=B6*B8*B9+B10*B11*B12", R["daily_video_min"], "分钟", "分析量的分母"),
        ("3", "平均单任务时长", "每日视频分钟 ÷ 每日任务", "=B28/B27", R["avg_video_min"], "分钟", "加权平均"),
        ("4", "平均处理时长", "视频时长×处理倍率 + 1", "=B29*B19+1", R["avg_proc_min"], "分钟", "墙钟，含固定开销"),
        ("5", "高峰小时任务", "每日任务×高峰占比", "=B27*B20/100", R["peak_jobs_hour"], "个/小时", "25% 集中在 1 小时"),
        ("6", "峰值同时分析", "高峰任务×处理时长/60×峰值系数", "=MAX(1,ROUNDUP(B31*B30/60*B21,0))", R["peak_jobs"], "个", "Little's law"),
        ("7", "Worker 节点", "峰值并发 ÷ 槽位（卡4/CPU3）+ HA", "=ROUNDUP(B32/IF(B13=\"300I Duo\",4,3),0)+IF(B15=\"是\",1,0)", R["workers_total"], "台", "向上取整"),
        ("8", "总 vCPU", "API 8 + Worker 32 + DB 8 + 存储 8 + 管理 4", "=IF(B15=\"是\",2,1)*8+B34*32+IF(B15=\"是\",2,1)*8+8+4", R["total_vcpu"], "核", "按节点规格累加"),
        ("9", "总内存", "API 32 + Worker 128 + DB 32 + 存储 64 + 管理 16", "=IF(B15=\"是\",2,1)*32+B34*128+IF(B15=\"是\",2,1)*32+64+16", R["total_ram"], "GB", ""),
        ("10", "加速卡", "卡模式时 = Worker 数", "=IF(B13=\"300I Duo\",B34,0)", R["cards"], "张", "每台 1 张"),
        ("11", "热存储", "日增 × 保留 × 1.5 峰值 × 1.2 开销", "=ROUNDUP(((B28*36/1024+B6*0.1)*B17*1.5/1024)*1.2/4,0)*4", R["hot_request_tb"], "TB", "36MB/视频分钟 + 0.1GB/用户"),
        ("12", "每日输入 token", "视频分钟×50k + 用户×360k", "=(B28*50000+B6*360000)/1000000", R["daily_tokens_in"] / 1e6, "M", "分析 50k/分钟；对话 18k×20"),
        ("13", "每日输出 token", "视频分钟×1.2k + 用户×24k", "=(B28*1200+B6*24000)/1000000", R["daily_tokens_out"] / 1e6, "M", ""),
        ("14", "LLM 峰值输入", "日 token×高峰占比/3600×1.6×1.1", "=B39*1000000*B20/100/3600*B21*1.1", R["peak_tps_in"], "tok/s", "1.1 为突发"),
        ("15", "LLM 设计输入", "max(6,500, 峰值×1.2)，取整 500", "=ROUNDUP(MAX(6500,B41*1.2)/500,0)*500", R["design_tps_in"], "tok/s", "工程下限 6,500"),
        ("16", "月度云费", "月输入 token×输入价 + 月输出×输出价", "=B39*30*B22+B40*30*B23", R["monthly_cloud"], "元/月", "按 4/12 元每百万"),
        ("17", "Capex", "BOM 小计 ×1.1 ×（1−抵扣%）", "='03_成本明细'!F23/10000", R["capex"] / 1e4, "万元", "含 10% 预备费"),
        ("18", "月度 Opex", "电费 + 维保 + 云 token", "='03_成本明细'!E29/10000", R["opex_month"] / 1e4, "万元", "PUE 1.5"),
        ("19", "3 年 TCO", "Capex + 月度 Opex×36", "=B44+B45*36", R["tco_3y"] / 1e4, "万元", "不含人力/土建"),
    ]
    refs = ["B27", "B28", "B29", "B30", "B31", "B32", "B34", "B35", "B36", "B37",
            "B38", "B39", "B40", "B41", "B42", "B43", "B44", "B45", "B46"]
    for i, (n, item, txt, xl, val, unit, note) in enumerate(rows):
        r = 6 + i
        ws.write(r, 0, n, b.f["td_c"])
        ws.write(r, 1, item, b.f["td"])
        ws.write(r, 2, txt, b.f["td"])
        ws.write_string(r, 3, xl, b.f["td"])
        ws.write_formula(r, 4, f"='01_计算器'!{refs[i]}", b.f["num1"], val)
        ws.write(r, 5, unit, b.f["td_c"])
        ws.write(r, 6, note, b.f["td"])
        ws.set_row(r, 26)

    ws.merge_range(26, 0, 26, 6, "B. 为什么默认配置是 37.1 万（逐项拆，默认参数）", b.f["h2"])
    b.th(ws, 27, ["#", "资源", "数量", "单价（元）", "金额（元）", "", "为什么是这个数量"])
    cost_rows = [
        ("API/Web 节点", 1, 28000, 28000, "演示不做 API 双活，1 台够"),
        ("CV Worker 节点", 2, 68000, 136000, "峰值 6 个任务 ÷ 4 槽/台 = 1.5 → 2 台"),
        ("Atlas 300I Duo", 2, 25000, 50000, "每台 Worker 1 张，共 2 张"),
        ("数据库节点", 1, 32000, 32000, "演示单库；生产主备才 2 台"),
        ("对象存储节点", 1, 55000, 55000, "热区 4TB，选 8TB 小配"),
        ("管理/监控 + 网关", 2, 18000, 36000, "监控 1.6 万 + LLM 网关 2 万"),
        ("网络/机柜/备份", 0, 0, 0, "复用 OpenLab 现有网络/机柜；无 HA 不配备份"),
    ]
    for i, (name, qty, price, amt, why) in enumerate(cost_rows):
        r = 28 + i
        ws.write_number(r, 0, i + 1, b.f["td_c"])
        ws.write(r, 1, name, b.f["td"])
        ws.write_number(r, 2, qty, b.f["num"])
        ws.write_number(r, 3, price, b.f["num"])
        ws.write_number(r, 4, amt, b.f["num"])
        ws.write(r, 5, "", b.f["td"])
        ws.write(r, 6, why, b.f["td"])
        ws.set_row(r, 24)
    ws.write(35, 0, "", b.f["td"])
    ws.write(35, 1, "小计", b.f["td"])
    ws.write(35, 2, "", b.f["td"])
    ws.write(35, 3, "", b.f["td"])
    ws.write_number(35, 4, 337000, b.f["num"])
    ws.write(35, 5, "", b.f["td"])
    ws.write_string(35, 6, "= 28,000+136,000+50,000+32,000+55,000+36,000", b.f["td"])
    ws.write(36, 0, "", b.f["td"])
    ws.write(36, 1, "预备费 10%", b.f["td"])
    ws.write(36, 2, "", b.f["td"])
    ws.write(36, 3, "", b.f["td"])
    ws.write_number(36, 4, 33700, b.f["num"])
    ws.write(36, 5, "", b.f["td"])
    ws.write(36, 6, "价格/配置浮动", b.f["td"])
    ws.write(37, 0, "", b.f["total_l"])
    ws.write(37, 1, "Capex 合计", b.f["total_l"])
    ws.write(37, 2, "", b.f["total_l"])
    ws.write(37, 3, "", b.f["total_l"])
    ws.write_number(37, 4, 370700, b.f["total_m"])
    ws.write(37, 5, "", b.f["total_l"])
    ws.write(37, 6, "默认参数，含 10% 预备费", b.f["td"])

    ws.merge_range(39, 0, 39, 6, "C. 关键假设（改这些数，结论会变）", b.f["h2"])
    assumptions = [
        "① 并发：高峰任务 × 处理时长/60 × 1.6 峰值系数；不是 50 路视频同时分析。",
        "② 处理倍率 2.5：1 分钟视频约需 2.5 分钟墙钟；卡方案可降到 2.0，纯 CPU 可能 3.0。",
        "③ 存储：36 MB/分析分钟（含标注视频/JSON/截图）+ 0.1 GB/用户/日；保留 30 天。",
        "④ Token：分析 50k 输入/视频分钟、1.2k 输出；对话 360k 输入/人/日、24k 输出。",
        "⑤ 价格：300I Duo 2.5 万/张、Worker 6.8 万/台、API 2.8 万/台、存储 5.5 万/台；2026-11 公开量级。",
        "⑥ 云单价 4/12 元每百万 token（DeepSeek 官方价 1.5–2×）；MaaS 实际报价需商务确认。",
        "⑦ 本表是演示平台预算，不含人力、机房土建、专线、模型适配（约 15 万）与运维。",
        "⑧ 300I Duo 的 YOLOX 吞吐、552B 在 910B 上的吞吐均为估算，需 POC 实测。",
        "⑨ CPU 基线：API/DB 可用通用 x86 8 vCPU；CV Worker 建议 x86_64、AVX2、2.5GHz+、8 物理核/16 线程、4 通道内存；鲲鹏 920 需 ARM 镜像并实测。",
        "⑩ 容器化：CV Worker 独立节点池 + Guaranteed QoS + static CPU pinning；300I Duo 走 Ascend device plugin；ONNX/OpenCV/ffmpeg 线程数要与 limit 对齐。",
        "⑪ 调用/上下文：50 帧≈200K/请求；1M 上下文。40 并发按 8 深(200K)+32 典型(30K)/60s≈2.56M TPM，取 3M TPM；若 40 个全 200K 需 8M TPM。日 token 仍按平均 25.3M 估，不按每个请求 200K 外推。",
        "⑫ 已有服务器：01 页只给总量，不要求按型号买整机；优先复用现有 vCPU/内存/存储， capex 只算卡/网络/存储缺口。",
    ]
    for i, t in enumerate(assumptions):
        ws.merge_range(40 + i, 0, 40 + i, 6, t, b.f["body"])
        ws.set_row(40 + i, 30)
    return ws


def main():
    b = Book()
    sheet_cover(b, b.wb.add_worksheet("00_封面"))
    sheet_calc(b, b.wb.add_worksheet("01_计算器"))
    sheet_budget(b, b.wb.add_worksheet("02_预算参考"))
    sheet_bom(b, b.wb.add_worksheet("03_成本明细"))
    sheet_help(b, b.wb.add_worksheet("04_说明"))
    sheet_logic(b, b.wb.add_worksheet("05_计算逻辑"))
    b.wb.close()
    print("written", OUT)


if __name__ == "__main__":
    main()

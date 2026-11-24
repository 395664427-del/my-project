# -*- coding: utf-8 -*-
"""生成《openJiuwen 隐患盘点与建议（通俗版）》Word 文档。"""
from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

EAST = "PingFang SC"
LATIN = "Calibri"
INK = RGBColor(0x1F, 0x2A, 0x37)
BLUE = RGBColor(0x1D, 0x4E, 0xD8)
RED = RGBColor(0xC0, 0x26, 0x26)
ORANGE = RGBColor(0xB4, 0x53, 0x09)
GRAY = RGBColor(0x6B, 0x72, 0x80)
GREEN = RGBColor(0x15, 0x80, 0x3D)

doc = Document()

# 页面 A4
for sec in doc.sections:
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
    sec.top_margin = sec.bottom_margin = Cm(2.2)
    sec.left_margin = sec.right_margin = Cm(2.4)


def style_font(style, size=11, bold=False, color=INK, east=EAST, latin=LATIN):
    style.font.name = latin
    style.font.size = Pt(size)
    style.font.bold = bold
    style.font.color.rgb = color
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), east)


style_font(doc.styles["Normal"], 11)
doc.styles["Normal"].paragraph_format.line_spacing = 1.35
doc.styles["Normal"].paragraph_format.space_after = Pt(6)
for name, size, color in (("Heading 1", 16, BLUE), ("Heading 2", 13, BLUE), ("Heading 3", 11.5, INK)):
    st = doc.styles[name]
    style_font(st, size, True, color)
    st.paragraph_format.space_before = Pt(14 if name == "Heading 1" else 10)
    st.paragraph_format.space_after = Pt(6)


def run_font(r, size=11, bold=False, color=INK, italic=False):
    r.font.name = LATIN
    r.font.size = Pt(size)
    r.font.bold = bold
    r.font.italic = italic
    r.font.color.rgb = color
    rpr = r._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), EAST)
    return r


def para(text="", size=11, bold=False, color=INK, align=None, space_after=6):
    p = doc.add_paragraph()
    if align is not None:
        p.alignment = align
    p.paragraph_format.space_after = Pt(space_after)
    if text:
        run_font(p.add_run(text), size, bold, color)
    return p


def label_para(label, text, label_color=BLUE):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(4)
    run_font(p.add_run(label), 11, True, label_color)
    run_font(p.add_run(text), 11)
    return p


def bullet(text, bold_prefix=None):
    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.space_after = Pt(3)
    if bold_prefix:
        run_font(p.add_run(bold_prefix), 11, True)
    run_font(p.add_run(text), 11)
    return p


def shade(cell, hexcolor):
    tcpr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), hexcolor)
    tcpr.append(shd)


def cell_text(cell, text, bold=False, color=INK, size=10.5):
    cell.text = ""
    p = cell.paragraphs[0]
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.space_before = Pt(2)
    run_font(p.add_run(text), size, bold, color)


def make_table(headers, rows, widths=None, header_fill="1D4ED8", zebra="F3F6FC"):
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(headers):
        cell_text(t.rows[0].cells[i], h, True, RGBColor(0xFF, 0xFF, 0xFF))
        shade(t.rows[0].cells[i], header_fill)
    for ri, row in enumerate(rows):
        cells = t.add_row().cells
        for ci, val in enumerate(row):
            cell_text(cells[ci], val)
            if ri % 2 == 1:
                shade(cells[ci], zebra)
    if widths:
        for ci, w in enumerate(widths):
            for row in t.rows:
                row.cells[ci].width = Cm(w)
    return t


def box(lines, fill="EEF4FF", border_color="1D4ED8"):
    t = doc.add_table(rows=1, cols=1)
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = t.rows[0].cells[0]
    shade(cell, fill)
    cell.text = ""
    first = True
    for text, bold in lines:
        p = cell.paragraphs[0] if first else cell.add_paragraph()
        first = False
        p.paragraph_format.space_after = Pt(4)
        run_font(p.add_run(text), 11, bold)
    return t


def issue(num, title, severity, analogy, happened, patched, upstream):
    doc.add_heading(f"问题 {num}｜{title}", level=2)
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(6)
    run_font(p.add_run(f"严重度：{severity}　"), 11, True, RED if severity.startswith("P0") else ORANGE)
    run_font(p.add_run("（P0=会出大事；P1=明显伤钱/伤效率/伤审计；P2=用着别扭）"), 10, False, GRAY)
    label_para("打个比方：", analogy)
    label_para("真实发生过什么：", happened)
    label_para("我们怎么堵上的：", patched)
    label_para("厂家该怎么修：", upstream)


# 页脚页码
footer = doc.sections[0].footer
fp = footer.paragraphs[0]
fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
run_font(fp.add_run("openJiuwen 隐患盘点与建议（通俗版） · 第 "), 9, False, GRAY)
r = fp.add_run()
run_font(r, 9, False, GRAY)
fld1 = OxmlElement("w:fldChar"); fld1.set(qn("w:fldCharType"), "begin")
instr = OxmlElement("w:instrText"); instr.text = "PAGE"
fld2 = OxmlElement("w:fldChar"); fld2.set(qn("w:fldCharType"), "end")
r._element.append(fld1); r._element.append(instr); r._element.append(fld2)
run_font(fp.add_run(" 页"), 9, False, GRAY)

# ===== 封面标题 =====
para("openJiuwen 隐患盘点与建议", 24, True, BLUE, WD_ALIGN_PARAGRAPH.CENTER, 4)
para("通俗版 · 写给非技术读者", 14, False, GRAY, WD_ALIGN_PARAGRAPH.CENTER, 4)
para("2026 年 11 月 23 日 · 依据 openjiuwen 0.1.11 版源码与真实运行记录核实", 10.5, False, GRAY,
     WD_ALIGN_PARAGRAPH.CENTER, 14)

box([
    ("一分钟看懂", True),
    ("① 我们的视频分析 AI 平台，核心用的是华为开源的 AI 助手框架 openJiuwen——相当于汽车的“发动机”。", False),
    ("② 这几个月我们修了很多故障。逐一追查后发现：其中 16 个故障的根子在“发动机”本身，7 个属于“致命”级别。", False),
    ("③ 每一次我们都只是自己悄悄打补丁，从来没有正式告诉过厂家——这就是“报漏了”。", False),
    ("④ 本文用大白话讲清楚这 16 个问题，并给出下一步建议：向厂家上报、给补丁装“报警器”、升级时逐项复核。", False),
])
para("", space_after=2)
para("阅读指引：正文尽量不用术语；每节先打比方，再讲真实事故。需要代码行号、复现脚本等技术细节时，"
     "见文末附录指向的技术版文档。", 10.5, False, GRAY)

# ===== 一、背景 =====
doc.add_heading("一、先弄懂三个词", level=1)
label_para("openJiuwen 是什么？",
           "一个开源的“AI 助手框架”（华为出品）。它负责让大模型按“思考→调用工具→看结果→再思考”的循环干活。"
           "我们的平台把视频分析能力做成一个个“工具”挂上去。打个比方：openJiuwen 是发动机和底盘，"
           "我们的平台是整辆车。车跑不动，有时是整车装配的问题，有时是发动机本身的缺陷——本文只讲后者。")
label_para("什么叫“上报上游”？",
           "把发动机本身的缺陷告诉厂家，让厂家在源头修掉。这样所有用这款发动机的用户都受益，"
           "我们也不用永远背着自己的补丁。开源项目的惯例是到它的代码仓库提“issue”（问题单）。")
label_para("什么叫“补丁”（workaround）？",
           "厂家没修之前，我们在自己这一侧绕着走的办法。补丁能治标，但有三个隐患："
           "一是厂家升级后行为可能变，补丁悄悄失效；二是新同事不知道有补丁，容易踩回原坑；"
           "三是问题只写在代码注释里，时间一长就被遗忘——这正是这次盘点发现的情况。")

# ===== 二、七个致命问题 =====
doc.add_heading("二、七个最严重的问题（P0）", level=1)
para("以下每个问题都真实发生过或经源码核实，按“比方→事故→补丁→厂家该修什么”讲。", 10.5, False, GRAY)

issue(1, "发动机把“我抛锚了”说成“到站了”", "P0 致命",
      "导航仪用同一句播报腔调说“已到达目的地”和“半路抛锚了”，乘客把抛锚播报当成了目的地。",
      "11 月 19 日一次真实分析任务跑满了轮次上限，框架没有报错，而是把一句英文错误"
      "“Max iterations reached without completion”（达到最大轮次仍未完成）塞进了“正常答案”字段。"
      "我们的系统当时只按关键词识别错误，没认出这句话，于是把错误文本当成正常结论送去审核、排版，"
      "用户最终看到一份莫名其妙的“未通过复核”报告。一次“力气用完了”被伪装成了“结论有问题”，排查方向完全带偏。",
      "现在同时识别“错误标记”和两种错误措辞，认出后改用最后一次真实回答，或如实报告“轮次用尽”，绝不让错误文本冒充答案。",
      "出错就明确报错（抛异常或给状态码），错误文字不许混进答案字段；“错误标记”的取值要写进公开文档并保证兼容。")

issue(2, "有些工具的“说明书”是空白的，AI 永远学不会用", "P0 致命",
      "控制面板上有几个按钮没贴任何标签和说明。AI 操作员不知道按了会发生什么、该怎么按，"
      "这几个按钮就等于废了——而且系统一声不吭，没有任何报警。",
      "11 月 17 日外部基准测试暴露：“放大看某个区域”“测量两个对象间距”这两个工具的关键参数，"
      "被定义成了“任意类型”。框架给“任意类型”生成的参数说明里连“该填什么形状”都没有，"
      "模型根本无从下手。生产记录里这两个工具从未成功执行过——凡是涉及位置、空间的题目必然失败，且失败是静默的。",
      "把参数类型改成明确的“对象/列表”，说明书立刻正常，工具恢复可用。",
      "对“任意类型”要么生成带说明的合法描述，要么在注册工具时就发出警告；不能让工具悄悄废掉。")

issue(3, "宣称“多车道并行”，其实是单车道，连刹车信号都过不去", "P0 致命",
      "导航说前方四车道并行，实际所有车挤一条道。更糟的是这条道还是刹车信号的唯一通道——"
      "一辆大货车（耗时工具）堵在路中间时，刹车信号也过不去。",
      "框架声称同一轮的多个工具会“并行执行”，但对最常见的同步工具，它直接在主线程上一个个跑。"
      "视频解码、目标检测动辄几秒，这期间整个系统卡住：进度推送、中途干预、甚至“到点强制停止”都失效。"
      "对 30 分钟以上的长视频，分析速度被这个缺陷直接锁死。",
      "我们自己重写了执行层：把耗时工具挪到后台线程、限制同时跑的数量，实现了真正的并行。"
      "（诚实说明：只有主调查链路用上了新执行层，另一条旧链路至今仍是串行。）",
      "同步工具自动挪到后台线程执行。这是几行代码的修复，收益巨大。")

issue(4, "所有用户共用一个工具架", "P0 致命",
      "餐厅全体厨师共用一个工具架，两把刀同名就会拿混；一位厨师收工把刀放回架子，"
      "可能把另一位正在用的刀也收走了。",
      "框架的工具注册表是“全局”的，不按用户、不按任务隔离。我们的平台是多用户的："
      "两个任务同时运行、工具同名时，要么第二个任务注册失败，要么先结束的任务清理工具时误伤还在跑的任务。"
      "多用户并发场景下这是必然冲突，不是偶发。",
      "给每个任务的工具发“唯一编号”（任务编号+工具名），各用各的架子，互不干扰。",
      "注册表按会话/任务隔离；同名工具的行为（报错还是覆盖）写进文档。")

issue(5, "默认把用户的问答写进“日记本”，留在服务器上", "P0 致命",
      "你请了个秘书，他默认把你和客户的每句对话都记在本子上，本子就摊在办公室桌上，谁路过都能翻。",
      "框架默认日志级别很低（INFO 级），会把完整的用户提问、工具返回内容写进服务器磁盘上的日志文件。"
      "我们实测发现一个 2.5MB 的框架日志文件直到今天还在写入，里面还有上千条重复的注册噪声。"
      "对多用户平台，这是隐私与合规风险：用户数据不该默认落盘。",
      "在加载框架之前，把日志级别调到“只记错误”、禁止写文件。注意这个补丁对“加载顺序”敏感，"
      "任何抢先加载框架的入口都可能漏配。",
      "默认不记录对话内容、不写文件；确需记录时提供显式开关并做脱敏。")

issue(6, "“帮我抓网页”功能：不安检，还把网址偷偷递给第三方", "P0 致命",
      "三个子问题，三个比方：① 快递员进楼不安检，可以直接被指使走进财务室；"
      "② 快递送不到时，擅自把包裹单（含门牌钥匙信息）复印给路边陌生人帮忙送；"
      "③ 出厂设置里写着厂家自己家的内部地址，还拼错了一个字母。",
      "① 框架的网页抓取工具不做任何安全检查：AI 可以被恶意网页内容指使去访问内网地址、"
      "云服务器密钥地址（行业术语叫 SSRF 攻击面）。② 本次审计新发现：抓取被拒绝（401/403/429）时，"
      "框架会自动把完整网址转发给第三方服务 r.jina.ai 重试——网址里可能带着签名令牌、内部路径，"
      "等于把钥匙信息外泄，此前从未有人记录过这条隐蔽通道。③ 内置的“免代理名单”硬编码了华为内网 IP，"
      "且“.myhuaweicloud.coms”多拼了一个 s，预期的绕过根本不生效。",
      "平台完全不用框架的抓取功能，自研了带安全检查的版本：禁内网、限协议、限重定向、限体积。",
      "默认禁止访问内网/元数据地址；转发第三方必须用户显式开启并明确告知；删除厂商私有配置、修正拼写。"
      "安全类问题建议走私有披露渠道优先处理。")

issue(7, "一种常见的“加保护壳”做法，会让整个程序崩溃", "P0 致命",
      "给手机加了个保护壳，结果壳挡住了充电口；插充电线的那一刻手机直接关机，"
      "屏幕上只显示一行看不懂的工程术语。",
      "给工具加一层“权限/预算检查”的保护壳，是几乎所有正规集成都会做的标准动作。"
      "但如果工具本身是“异步”类型、保护壳是“同步”的，框架不会等工具干完活，"
      "而是把一个没完成的“半成品”一路带到存档环节，然后崩溃（报错 cannot pickle 'coroutine' object，"
      "意思是“没法保存一个没干完的活”）。错误信息难懂，排查成本高。",
      "我们的保护壳严格保持工具原来的类型：异步工具配异步壳，同步工具配同步壳。",
      "发现“半成品”时要么等它完成，要么立刻报一句人话错误，别让它在存档环节炸。")

# ===== 三、另外九个 =====
doc.add_heading("三、另外九个问题（一览表）", level=1)
para("严重度低一些，但同样值得上报。每条一句话讲清楚。", 10.5, False, GRAY)
make_table(
    ["编号", "级别", "大白话解释", "实际影响"],
    [
        ["S8", "P1", "框架干完活不报“耗了多少油”（token 用量），要自己装电表",
         "成本核算默认失明，曾把用量记成 0；我们靠监听每次调用才补上账"],
        ["S9", "P1", "“重试次数”这个设置在两处含义不同：一处 0=至少发一次，另一处 0=一次都不发；默认重试 3 次、回答长度不设上限",
         "浪费钱和时间；“一次没发”还会被伪装成“模型失败”"],
        ["S10", "P1", "对话历史默认“无限长”，越跑越慢直到模型拒收；自带的“字数统计器”对非 OpenAI 模型不准，首次使用还要联网",
         "长任务每轮越来越慢；离线环境可能卡住"],
        ["S11", "P1", "会话数据用 pickle 格式保存——这种格式被读取时能执行任意代码；会话不显式清理就一直占内存",
         "存储被共享/篡改时有安全风险；内存缓慢增长"],
        ["S12", "P1", "参数检查极严又不懂变通：模型输出稍有出入就全拒，报错还是模型看不懂的术语",
         "曾出现 16 次调用全被拒、AI 一个画面都看不到；我们在边界加了“翻译层”"],
        ["S13", "P1", "默认“最多 5 轮”对复杂任务太少，且没有“时间预算”管理",
         "容易触顶，一触顶就掉进问题 1 的毒答案"],
        ["S14", "P2", "工具包装接口不友好：标准包装手法会破坏注册，只能改框架私有内部",
         "每个集成方都要踩一遍坑"],
        ["S15", "P2", "框架要求一个“常驻的异步事件循环”，普通 Web 服务得自己搭",
         "接入成本高，我们自建了专用线程"],
        ["S16", "P2", "部分类型说明在生成时被“压缩失真”（多类型可选参数变成含糊的“对象”）",
         "模型拿到的说明书质量下降"],
    ],
    widths=[1.3, 1.3, 7.2, 6.2],
)

# ===== 四、澄清 =====
doc.add_heading("四、别冤枉好人：这些是我们自己的问题", level=1)
para("下面这些故障虽然也发生在同一套系统里，但根子在我们自己的代码或配置，已经修好，"
     "不应该报给厂家。列出来是为了上报时不夸大、不稀释焦点——报得准，厂家才重视。", 11)
make_table(
    ["我们自己的问题", "一句话解释"],
    [
        ["并行工具“成本串账”", "几个工具共用一个账本，先记完的把别人的账也清了"],
        ["证据存储的安全限值过紧", "我们给证据库设的单条体积/数组长度上限，把大证据拒之门外"],
        ["“覆盖快照”越滚越大", "我们往每个工具结果里塞了冗余状态，长视频后半被撑爆"],
        ["交付要求是空占位", "提示词里出现“表格”就生成一个永远无法完成的交付项"],
        ["复核读取帧数类型崩溃", "把“帧数”当“帧列表”读，类型没分清"],
        ["单模型“自己审自己”", "部署时回答和复核用了同一个模型，独立性天然不满足"],
        ["历史压缩后“失忆”", "我们的压缩策略把证据压成了指针，模型写结论时看不到原文"],
        ["重试 0 次=不发请求", "我们自研客户端的语义错误（与厂家 S9 同形，但代码是我们写的）"],
        ["480 秒强制停止", "我们自己的预算表定得太紧"],
        ["网关地址被安全闸误杀", "我们的地址校验把代理环境下的正常网关当成了攻击"],
    ],
    widths=[5.2, 10.8],
)

# ===== 五、建议 =====
doc.add_heading("五、接下来怎么办（建议）", level=1)
label_para("建议 1｜向厂家正式上报（最优先）。",
           "把 7 个 P0 问题按顺序提到官方仓库的问题区（gitcode.com/openJiuwen/agent-core，"
           "来自软件包自带的官方信息）。安全问题（问题 6）建议先走私有披露渠道。"
           "技术版文档里已备好问题单模板和最小复现步骤，可直接使用。")
label_para("建议 2｜给我们的补丁装“报警器”。",
           "把每个补丁对应的框架行为写成自动化测试：框架一升级，行为若有变化立刻报警，"
           "防止补丁悄悄失效。目前多数测试只测我们自己的代码，测不到框架本身。")
label_para("建议 3｜升级框架时逐项复核。",
           "技术版文档附了一张升级核对清单（11 项）。每确认一项已修好，才撤掉对应补丁；"
           "一次撤一项，撤完用真实任务重跑验证，不许批量撤。")
label_para("建议 4｜建立“框架缺陷台账”。",
           "今后每给框架打一个补丁，必须同步登记：问题、根因、复现方法、上报状态。"
           "不允许致命问题只活在代码注释里。本次盘点的文档就是台账第一版。")
label_para("建议 5｜日常盯几个仪表。",
           "框架日志文件的增长、成本“电表”的失败率、错误答案标记的出现率——"
           "这些数字异常就是框架行为变化的早期信号。")

# ===== 附录 =====
doc.add_heading("附录 A｜小词典（大白话版）", level=1)
make_table(
    ["术语", "大白话解释"],
    [
        ["SDK / 框架", "别人写好的“半成品程序”，我们拿来组装成自己的产品，相当于发动机"],
        ["Bug", "程序里的缺陷/故障"],
        ["上游 / 上报", "框架的原作者；把缺陷告诉他们叫上报"],
        ["补丁（workaround）", "源头没修时，我们自己在旁边绕着走的办法"],
        ["日志", "程序运行时写的“日记”，记录它做了什么"],
        ["Token", "大模型计费和处理文字的单位，约等于“字/词块”，可理解为油耗"],
        ["Schema / 参数说明", "工具的“说明书”：告诉 AI 每个参数该填什么形状"],
        ["事件循环", "异步程序的“总调度台”，所有任务排队经它分发"],
        ["同步 / 异步", "同步=打电话等对方说完才挂；异步=发消息后先干别的，回复来了再处理"],
        ["SSRF", "一种攻击：诱骗服务器去访问它本不该访问的内部地址"],
        ["pickle", "Python 的一种存档格式，特点是“读档时能执行代码”，共享存储时有风险"],
        ["P0 / P1 / P2", "严重度分级：P0=会出大事；P1=明显伤钱/效率/审计；P2=用着别扭"],
    ],
    widths=[4.2, 11.8],
)

doc.add_heading("附录 B｜技术细节在哪里", level=1)
para("本文是通俗版。完整的证据链（真实运行编号、代码文件与行号、提交记录、最小复现脚本、"
     "上报问题单模板、升级核对清单）在技术版文档：", 11)
para("docs/diagnostics/openjiuwen-sdk-issues-and-recommendations-2026-11-23.md", 10.5, True, BLUE)
para("证据来源一句话：所有结论来自三类材料——平台真实运行记录、我们的修复提交历史、"
     "openjiuwen 0.1.11 源码逐行核对；关键行为（空白说明书、默认日志、错误答案字段）"
     "已在本机用最小脚本复现。本文未新增任何真实模型运行，不构成新的质量结论。", 10.5, False, GRAY)

doc.core_properties.title = "openJiuwen 隐患盘点与建议（通俗版）"
doc.core_properties.author = "AIVideoPlatform 团队"
doc.core_properties.subject = "openjiuwen 0.1.11 SDK 缺陷盘点与上报建议"

OUT = "deliverables/openJiuwen问题报告-通俗版-2026-11-23.docx"
doc.save(OUT)
print("saved:", OUT)
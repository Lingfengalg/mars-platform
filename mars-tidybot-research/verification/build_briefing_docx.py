"""
生成用于 MARS 组会/导师汇报的单一综合 Word 文档：
deliverables/MARS_TidyBot调研与原型落地汇报.docx
"""

import re
from pathlib import Path
from docx import Document
from docx.shared import Inches, Pt, RGBColor, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn, nsdecls


ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = ROOT / "deliverables" / "MARS_TidyBot调研与原型落地汇报.docx"

# 配色方案（稳重学术蓝灰系）
NAVY = RGBColor(0x1B, 0x36, 0x5D)
SLATE = RGBColor(0x2B, 0x54, 0x7E)
DARK_TEXT = RGBColor(0x1F, 0x29, 0x37)
MUTED_TEXT = RGBColor(0x4B, 0x55, 0x63)
WARN_TITLE = RGBColor(0x92, 0x40, 0x0E)
HEX_NAVY = "1B365D"
HEX_ZEBRA = "F4F7FA"
HEX_BORDER = "CBD5E1"
HEX_INFO_BG = "EEF4FB"
HEX_INFO_BORDER = "2B547E"
HEX_WARN_BG = "FFF8E7"
HEX_WARN_BORDER = "D97706"


def set_run_font(run, font_name="微软雅黑", east_asia="微软雅黑", size_pt=10.5, bold=False, color=DARK_TEXT, italic=False):
    run.font.name = font_name
    run.font.size = Pt(size_pt)
    run.bold = bold
    run.italic = italic
    if color is not None:
        run.font.color.rgb = color
    rPr = run._r.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:eastAsia"), east_asia)


def add_rich_runs(paragraph, text: str, base_size=10.5, base_color=DARK_TEXT, base_bold=False):
    """解析内联标记：**加粗** 与 `代码`（含加粗内部嵌套代码），渲染为 Word 格式而非原始符号。"""
    pattern = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`)")
    for part in pattern.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            inner = part[2:-2]
            for sub in re.split(r"(`[^`]+`)", inner):
                if not sub:
                    continue
                if sub.startswith("`") and sub.endswith("`"):
                    r = paragraph.add_run(sub[1:-1])
                    set_run_font(r, font_name="Consolas", east_asia="微软雅黑", size_pt=max(9.0, base_size - 0.5), bold=True, color=base_color)
                else:
                    r = paragraph.add_run(sub)
                    set_run_font(r, size_pt=base_size, bold=True, color=base_color)
        elif part.startswith("`") and part.endswith("`"):
            r = paragraph.add_run(part[1:-1])
            code_color = base_color if base_bold else SLATE
            set_run_font(r, font_name="Consolas", east_asia="微软雅黑", size_pt=max(9.0, base_size - 0.5), bold=base_bold, color=code_color)
        else:
            r = paragraph.add_run(part)
            set_run_font(r, size_pt=base_size, bold=base_bold, color=base_color)


def add_heading_1(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(14)
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.keep_with_next = True
    # 底部细分隔线提升层次
    pBdr = parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="8" w:space="3" w:color="{HEX_NAVY}"/></w:pBdr>')
    p._p.get_or_add_pPr().append(pBdr)
    add_rich_runs(p, text, base_size=14, base_color=NAVY, base_bold=True)
    return p


def add_heading_2(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    add_rich_runs(p, text, base_size=12, base_color=SLATE, base_bold=True)
    return p


def add_body(doc, text, space_after=4):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.line_spacing = 1.25
    add_rich_runs(p, text, base_size=10.5, base_color=DARK_TEXT)
    return p


def add_bullet(doc, text, level=0):
    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.left_indent = Inches(0.28 + 0.22 * level)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(2.5)
    p.paragraph_format.line_spacing = 1.22
    add_rich_runs(p, text, base_size=10.0, base_color=DARK_TEXT)
    return p


def add_callout(doc, title: str, lines: list[str], kind="info"):
    bg = HEX_WARN_BG if kind == "warn" else HEX_INFO_BG
    bdr = HEX_WARN_BORDER if kind == "warn" else HEX_INFO_BORDER
    t_color = WARN_TITLE if kind == "warn" else NAVY

    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    cell.width = Cm(16.6)
    tcPr = cell._tc.get_or_add_tcPr()
    tcPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{bg}"/>'))
    tcPr.append(
        parse_xml(
            f'<w:tcBorders {nsdecls("w")}>'
            f'<w:top w:val="none"/><w:right w:val="none"/><w:bottom w:val="none"/>'
            f'<w:left w:val="single" w:sz="24" w:space="0" w:color="{bdr}"/>'
            f'</w:tcBorders>'
        )
    )
    tcPr.append(
        parse_xml(
            f'<w:tcMar {nsdecls("w")}>'
            f'<w:top w:w="100" w:type="dxa"/><w:bottom w:w="100" w:type="dxa"/>'
            f'<w:left w:w="180" w:type="dxa"/><w:right w:w="140" w:type="dxa"/>'
            f'</w:tcMar>'
        )
    )
    p0 = cell.paragraphs[0]
    p0.paragraph_format.space_before = Pt(0)
    p0.paragraph_format.space_after = Pt(3)
    r0 = p0.add_run(title)
    set_run_font(r0, size_pt=10.5, bold=True, color=t_color)

    for idx, line in enumerate(lines):
        p = cell.add_paragraph()
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(2 if idx < len(lines) - 1 else 0)
        p.paragraph_format.line_spacing = 1.2
        add_rich_runs(p, line, base_size=9.5, base_color=DARK_TEXT)

    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(4)


def add_code_block(doc, code_lines: list[str]):
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    cell.width = Cm(16.6)
    tcPr = cell._tc.get_or_add_tcPr()
    tcPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="F8FAFC"/>'))
    tcPr.append(
        parse_xml(
            f'<w:tcBorders {nsdecls("w")}>'
            f'<w:top w:val="single" w:sz="4" w:space="0" w:color="{HEX_BORDER}"/>'
            f'<w:left w:val="single" w:sz="4" w:space="0" w:color="{HEX_BORDER}"/>'
            f'<w:bottom w:val="single" w:sz="4" w:space="0" w:color="{HEX_BORDER}"/>'
            f'<w:right w:val="single" w:sz="4" w:space="0" w:color="{HEX_BORDER}"/>'
            f'</w:tcBorders>'
        )
    )
    tcPr.append(
        parse_xml(
            f'<w:tcMar {nsdecls("w")}>'
            f'<w:top w:w="90" w:type="dxa"/><w:bottom w:w="90" w:type="dxa"/>'
            f'<w:left w:w="140" w:type="dxa"/><w:right w:w="140" w:type="dxa"/>'
            f'</w:tcMar>'
        )
    )
    p = cell.paragraphs[0]
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.12
    r = p.add_run("\n".join(code_lines))
    set_run_font(r, font_name="Consolas", east_asia="微软雅黑", size_pt=8.5, color=DARK_TEXT)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(4)


def add_styled_table(doc, headers: list[str], rows: list[list[str]], col_widths_cm: list[float]):
    tbl = doc.add_table(rows=len(rows) + 1, cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False

    # 设置全局细边框
    tblPr = tbl._tbl.tblPr
    tblPr.append(
        parse_xml(
            f'<w:tblBorders {nsdecls("w")}>'
            f'<w:top w:val="single" w:sz="6" w:space="0" w:color="{HEX_NAVY}"/>'
            f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="{HEX_NAVY}"/>'
            f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{HEX_BORDER}"/>'
            f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{HEX_BORDER}"/>'
            f'<w:left w:val="none"/><w:right w:val="none"/>'
            f'</w:tblBorders>'
        )
    )

    # 表头
    hdr_row = tbl.rows[0]
    trPr = hdr_row._tr.get_or_add_trPr()
    trPr.append(parse_xml(f'<w:tblHeader {nsdecls("w")}/>'))
    trPr.append(parse_xml(f'<w:cantSplit {nsdecls("w")}/>'))
    for j, text in enumerate(headers):
        cell = hdr_row.cells[j]
        cell.width = Cm(col_widths_cm[j])
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        tcPr = cell._tc.get_or_add_tcPr()
        tcPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{HEX_NAVY}"/>'))
        tcPr.append(
            parse_xml(
                f'<w:tcMar {nsdecls("w")}>'
                f'<w:top w:w="80" w:type="dxa"/><w:bottom w:w="80" w:type="dxa"/>'
                f'<w:left w:w="100" w:type="dxa"/><w:right w:w="100" w:type="dxa"/>'
                f'</w:tcMar>'
            )
        )
        p = cell.paragraphs[0]
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        r = p.add_run(text)
        set_run_font(r, size_pt=9.0, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))

    # 数据行
    for i, row_data in enumerate(rows):
        row = tbl.rows[i + 1]
        r_trPr = row._tr.get_or_add_trPr()
        r_trPr.append(parse_xml(f'<w:cantSplit {nsdecls("w")}/>'))
        fill = HEX_ZEBRA if i % 2 == 1 else "FFFFFF"
        for j, text in enumerate(row_data):
            cell = row.cells[j]
            cell.width = Cm(col_widths_cm[j])
            cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP
            tcPr = cell._tc.get_or_add_tcPr()
            tcPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill}"/>'))
            tcPr.append(
                parse_xml(
                    f'<w:tcMar {nsdecls("w")}>'
                    f'<w:top w:w="70" w:type="dxa"/><w:bottom w:w="70" w:type="dxa"/>'
                    f'<w:left w:w="100" w:type="dxa"/><w:right w:w="100" w:type="dxa"/>'
                    f'</w:tcMar>'
                )
            )
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.15
            add_rich_runs(p, text, base_size=8.8, base_color=DARK_TEXT)

    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(4)


def add_page_number_footer(section):
    footer = section.footer
    p = footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r1 = p.add_run("MARS 多模态感知与三维重建智能收纳系统 · TidyBot 调研汇报    |    第 ")
    set_run_font(r1, size_pt=8.5, color=MUTED_TEXT)
    fldSimple = OxmlElement("w:fldSimple")
    fldSimple.set(qn("w:instr"), "PAGE")
    p._p.append(fldSimple)
    r2 = p.add_run(" 页")
    set_run_font(r2, size_pt=8.5, color=MUTED_TEXT)


def build_document():
    doc = Document()

    # 页面设置：A4，适度紧凑页边距以适配 16.6cm 内容宽
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(2.0)
    section.left_margin = Cm(2.2)
    section.right_margin = Cm(2.2)
    section.different_first_page_header_footer = True
    add_page_number_footer(section)

    # 设置正文默认样式
    normal_style = doc.styles["Normal"]
    normal_style.font.name = "微软雅黑"
    normal_style.font.size = Pt(10.5)

    # ==================== 汇报标题头 ====================
    p_tag = doc.add_paragraph()
    p_tag.paragraph_format.space_before = Pt(4)
    p_tag.paragraph_format.space_after = Pt(2)
    r_tag = p_tag.add_run("北京邮电大学大学生雏雁计划项目（MARS）· 开源调研与工程落地汇报")
    set_run_font(r_tag, size_pt=9.5, bold=True, color=SLATE)

    p_title = doc.add_paragraph()
    p_title.paragraph_format.space_before = Pt(2)
    p_title.paragraph_format.space_after = Pt(6)
    r_title = p_title.add_run("TidyBot 开源项目调研分析及 MARS 原型仓库对接方案")
    set_run_font(r_title, size_pt=20, bold=True, color=NAVY)

    p_sub = doc.add_paragraph()
    p_sub.paragraph_format.space_before = Pt(0)
    p_sub.paragraph_format.space_after = Pt(10)
    add_rich_runs(p_sub, "机制剖析 · 离线缓存全量复现 · 能力边界对照 · `ai-storage-assistant` 改造路径 · 开源许可合规", base_size=10.5, base_color=MUTED_TEXT)

    add_styled_table(
        doc,
        ["汇报维度", "核验基准与对应依据"],
        [
            ["**承接交接文档**", "《MARS 项目背景与 TidyBot 调研交接》（2026 年 11 月 17 日）"],
            ["**调研目标项目**", "`jimmyyhwu/tidybot`（Commit `c060278de506699b46ff7361357109cf9dcd5654`，MIT）；论文 `arXiv:2305.05658v2`"],
            ["**项目立项依据**", "《MARS 多模态感知与三维重建智能收纳系统》立项申请书（2026-11-09 填报；指导教师：鲁鹏；负责人：贺虹博）"],
            ["**现有原型仓库**", "`Lingfengalg/ai-storage-assistant`（Commit `b7367163f242002d1cb703e9a102b13ec86bc50d`，FastAPI + SQLite + Three.js + VGGT）"],
        ],
        [3.8, 12.8],
    )

    add_callout(
        doc,
        "核心汇报口径说明（严格区分证据来源）",
        [
            "1. 本报告严格区分 **论文方案（Alg.1）**、**仓库实际代码（c060278de5）**、**官网演示说明** 与 **本地离线验证/自主原型实验**。",
            "2. 所有性能指标均注明测试条件，**不将 TidyBot 的纯文本/空地面基准指标直接等同于 MARS 的桌面/柜格性能**。",
        ],
        kind="info",
    )

    # ==================== 一、一页核心结论 ====================
    add_heading_1(doc, "一、汇报总览：核心结论（3 借鉴 · 2 限制 · 1 优先场景）")

    add_styled_table(
        doc,
        ["类别", "核心条目", "事实依据与对 MARS 的落地指向"],
        [
            [
                "**值得借鉴 1**",
                "**两段式偏好归纳 + 可读总结中间层**",
                "先由 LLM 总结少量示例为自然语言再推理，基准准确率从 **78.5%** 提至 **91.2%**。接入 **E（贺虹博）+ B（杜晟铭）**：用 Qwen3-VL 先生成人类可读草稿，再转结构化约束。",
            ],
            [
                "**值得借鉴 2**",
                "**LLM 主动收缩视觉识别词表**",
                "将开放物体名词收敛至当前用户规则关心的 2–5 个类别后，免微调 CLIP 分类准确率从全名 **52.3%** 跃升至 **95.5%**。接入 **B（杜晟铭）**：配合 SAM 3/跨视角关联缩小语义误判。",
            ],
            [
                "**值得借鉴 3**",
                "**离线缓存 + 高频执行无 LLM 解耦**",
                "仓库 `demo.py` 在线循环**零 LLM 调用**，规则固化且配套 `openai-cache.pkl` 缓存。接入 **E（贺虹博）+ C（耿東轩）**：在 SQLite 落库请求缓存表，规划求解完全交给确定性算法/CP-SAT。",
            ],
            [
                "**主要限制 1**",
                "**扁平规则表达，零三维几何与物理约束**",
                "TidyBot 仅支持 `类别→容器` 与 `place/toss`；基准审计显示频次（0/96）、固定不动（0/96）、开盖净空（0/96）、防叠放（0/96）均空白，37/96 场景存在过泛化或尺寸盲猜错误。",
            ],
            [
                "**主要限制 2**",
                "**强耦合停服接口与闭源硬件，无规则交互 UI**",
                "依赖已于 2024-01-04 停服的 `text-davinci-003` 与闭源底盘 `Mobile_Manipulation_Dev`；`supervised` 模式仅按回车放行动作，无规则核对与冲突处理界面。",
            ],
            [
                "**优先验证场景**",
                "**单张书桌局部闭环（固定路由器 + 常用耳机 + 常开工具盒）**",
                "紧扣 **2026-11 前期节点**：1 次串联硬锁定、高频前排、开盖留空、AI 冲突弹窗消解及搬移先后顺序，直接打通 **B→E→C→D** 四端接口。",
            ],
        ],
        [2.6, 4.4, 9.6],
    )

    # ==================== 二、TidyBot 项目概况与实现机制 ====================
    add_heading_1(doc, "二、TidyBot 项目概况与实现机制剖析")

    add_heading_2(doc, "2.1 仓库架构与运行环境边界")
    add_body(
        doc,
        "TidyBot 由普林斯顿、斯坦福、Google 等团队发表于 IROS 2023 与 *Autonomous Robots* 2023。代码仓库（MIT 协议）包含四大目录："
        "`benchmark/`（96 场景文本基准与评测 Notebook）、`server/`（Ubuntu 工作站端感知与控制）、`robot/`（Kinova Gen3 机械臂与移动底盘控制）及 `stl/`（相机打印支架）。"
        "完整真机运行需 Ubuntu 20.04、三套 Conda 环境（含 `tensorflow==2.9.2`、`pytorch==1.12.1`、CUDA）、双吊顶 Logitech 相机与专属移动底盘。",
    )

    add_heading_2(doc, "2.2 信息流转与“论文 vs 仓库实现”关键差异")
    add_body(
        doc,
        "源码实读发现一个易被忽略的关键架构事实：**论文第 5 页 Algorithm 1 将 `LLM.GetReceptacle` 与 `LLM.GetPrimitive` 画在机器人的 `while True` 在线主循环内；"
        "但在仓库真实工程代码中，全部 LLM 调用均已在离线 Notebook 中执行完毕**，在线控制循环完全不调用大模型：",
    )
    add_bullet(doc, "**阶段一（离线归纳，`server/summarization.ipynb`）**：输入 4–10 个 `pick_and_place(obj, recep)` 与动作示例，用 Pythonic 代码格式提示 `text-davinci-003`（`temperature=0`）补全 `# Summary:`；再抽取 2–5 个抽象类别词 `categories`，映射到容器与 `place/toss`，保存为静态 `server/preferences/<scenario>.yml`。")
    add_bullet(doc, "**阶段二（在线感知定位，`server/demo.py` + `server/vild.py`）**：双吊顶相机 720p 去畸变拼接后送入 ViLD，仅传入泛化提示词 `categories=['object']`；`filter_detection_output()`（`demo.py#L88-L191`）会屏蔽机器人本体与 YAML 中硬编码的所有容器边界框，**因此只检测散落空地面上的待拾取物**。")
    add_bullet(doc, "**阶段三（近距识别与字典查表，`robot/controller.py` + `demo.py`）**：底盘通过 `OccupancyMap`（2D 矩形膨胀 + Cython SPFA）和 ArUco 码行驶至目标旁 0.55 m，由前视相机拍居中特写，送入 `ClipClassifier`（`ViT-B/32`）在精简 `categories` 词表中分类；随后 `demo.py#L235` 直接执行 `self.preferences['placements'][detected_object]` 纯字典查表并执行动作。")
    add_bullet(doc, "**人工确认边界（`supervised` 模式）**：`demo.py#L300-L370` 默认每次执行前需操作者在 OpenCV 窗口按 `<Enter>` 放行。但该确认**仅面向物理运动安全，不提供对 LLM 总结文本或规则冲突的查看与编辑入口**。")

    # ==================== 三、最小可复现验证与实测分析 ====================
    add_heading_1(doc, "三、最小可复现验证与实测分析")

    add_heading_2(doc, "3.1 Part A：官方代码尝试与官方缓存离线全量复现")
    add_body(
        doc,
        "在当前本地环境（Windows + Python 3.14.7，无 GPU 节点、无机械臂及无 `OPENAI_API_KEY`）下依次尝试不依赖硬件的官方入口：",
    )
    add_bullet(doc, "`python benchmark.py`：**直接运行通过**（`exit_code=0`），内置 4 组 `check_placements` 单元测试全部成立。")
    add_bullet(doc, "`python openai_cache.py`：**运行报错** `ModuleNotFoundError: No module named 'openai'`；进一步核查确认 `text-davinci-003` 已于 **2024 年 1 月 4 日由 OpenAI 停服下线**，旧版 `/v1/completions` 接口无法在无改写与无密钥情况下直接请求。")
    add_bullet(doc, "`python occupancy_map.py` 与 `demo.py --help`：分别报 `No module named 'scipy'` 与 `No module named 'matplotlib'`，且依赖 Cython 编译与吊顶相机。")
    add_body(
        doc,
        "**离线缓存复现突破**：审计 `benchmark/openai_cache.py` 发现仓库随附了 `benchmark/data/openai-cache.pkl`（1.21 MB，含 **821 条官方缓存记录**）。"
        "通过脚本 `verification/verify_benchmark_cache.py` 仅注入只读 `OpenAIObject` 反序列化存根（严禁联网，Cache Miss 即报错），**实现了 4 个官方基准 Notebook 与 9 个真实场景规则生成的 100% 缓存命中复现**：",
    )

    add_styled_table(
        doc,
        ["评测方法（官方 Notebook）", "Unseen 实测", "Seen 实测", "论文值", "测试条件与真实归因"],
        [
            ["`method_summarization.ipynb`（本文方法）", "**91.2%**", "**91.8%**", "91.2% / 91.8%", "96 场景 672+672 纯英文文本样本；`text-davinci-003`, `T=0`"],
            ["`method_examples_only.ipynb`（无总结）", "78.5%", "—", "78.5%", "跳过中间总结直接 Few-Shot，泛化下降 12.7 个百分点"],
            ["`method_commonsense.ipynb`（无示例）", "45.6%", "45.0%", "45.6% / 45.0%", "仅靠常识无法拟合个体差异"],
            ["`method_placement_only.ipynb`（人工总结）", "97.5%", "97.1%", "97.5% / 97.1%", "直接使用人工 `annotator_notes` 作为规则上限"],
            ["`server/summarization.ipynb`（9 真机场景）", "100% 匹配", "—", "100% 一致", "`test` 与 `scenario-01`~`08` 生成结果与仓库 YAML 逐项一致"],
        ],
        [4.8, 2.0, 2.0, 2.4, 5.4],
    )

    add_body(
        doc,
        "**失败案例与测试条件警惕**：对官方缓存的逐场景审计显示，**37/96 个场景在 unseen 上未达到 100%**："
        "典型错误包括 **过度泛化**（如 Scenario #1 将“水果”误归纳为 `food`）、**合并同类容器**（Scenario #20 将“左箱放塑料、右箱放木头”合并为 `storage boxes` 导致左右混放全错）、"
        "以及 **盲猜物理尺寸**（Scenario #11 将 `toaster oven` 错放进小 `cabinet`）。此外，论文真机 **85.0%**（240 件物品、15–20 秒/件）是在**无杂物遮挡的平坦地板与硬编码容器坐标**下测得，绝不可直接作为 MARS 桌面/多格柜体的性能基线。"
        "若后续负责人决定对全新中文场景进行在线 API 试验，需将调用迁移至 `/v1/chat/completions` 接口并提供可用模型密钥（单场景 3–5 次调用约消耗 1500–3000 tokens，百次级实验预算仅数元人民币）。",
    )

    add_heading_2(doc, "3.2 Part B：自行构造、非官方复现的 MARS 桌面对比原型")
    add_callout(
        doc,
        "非官方复现声明",
        [
            "本小节对应的 `verification/mars_rule_grounding_demo.py` 为**自行构造的 MARS 接口验证原型，不属于 TidyBot 官方代码或运行结果**，用于验证“自然语言→结构化规则→冲突检测→有序搬移”的完整逻辑。",
        ],
        kind="warn",
    )
    add_body(
        doc,
        "构造 1.2 m × 0.6 m 书桌场景（`y=0` 为靠近用户的桌面前端）：`obj_router`（0.22×0.16×0.18 m，位于 `(0.98, 0.46)`）、`obj_toolbox`（0.30×0.22×0.12 m，初始霸占前排 `(0.35, 0.18)`，需 0.22 m 开盖留空）、`obj_headphones`（0.20×0.18×0.08 m，初始在后排 `(0.38, 0.42)`，每天使用），并故意加入一条冲突 AI 草稿规则 `R4`（“把耳机放到工具盒上面更省空间”）。实测输出如下：",
    )
    add_bullet(doc, "**TidyBot 原生格式投影（信息严重丢失）**：只能输出 `{\"路由器\": \"desk\", \"工具盒\": \"desk\", \"耳机\": \"desk\"}`，丢失不可移动性、高频靠前、开盖净空与搬动顺序。")
    add_bullet(doc, "**MARS 冲突自动捕获**：系统识别出 `C1 (PREFERENCE_VS_FUNCTIONAL_CLEARANCE)`——来源为 `LLM_DRAFT` 的软建议 `R4` 违反了来源为 `USER_CONFIRMED` 的硬约束 `R3`（工具盒上方需留空 0.22 m），随即向前端推送保留 `R3` 拒绝 `R4` 或改为可中断暂放的交互选项。")
    add_bullet(doc, "**冲突消解后的可执行步骤**：系统检测到工具盒后移目标 `(0.35, 0.42)` 与耳机当前占位交叠，输出有序步骤：**步骤 1 先拿起后排耳机腾空 → 步骤 2 工具盒移至后排留空区 `(0.35, 0.42)` → 步骤 3 耳机放至前排高频区 `(0.35, 0.14)`；路由器全程固定不动**。")

    # ==================== 四、与 MARS 需求及现有原型仓库对照 ====================
    add_heading_1(doc, "四、与 MARS 立项需求及现有原型仓库（`b7367163f2`）的深度对照")

    add_heading_2(doc, "4.1 TidyBot 能力边界逐项对照表")
    add_styled_table(
        doc,
        ["能力维度", "MARS 核心需求", "TidyBot 现状", "源码 / 论文 / 基准审计实测证据"],
        [
            ["语义分类与偏好归纳", "理解用途、分组与习惯", "**已较成熟**", "Bench 91.2%；`summarization.ipynb` 抽取精简词表驱动 CLIP 达 95.5%"],
            ["实际三维尺寸与容积", "提取毫米级尺寸防越界", "**未实现**", "`vild.py` 仅 2D 框；`scenarios.yml` 无物品尺寸；10/96 基准仅文字猜大小"],
            ["支撑关系与堆叠安全", "层板/单级稳定支撑面", "**极有限**", "仅 `demo.py#L255-L262` 对 `coffee table`/`sofa` 做 1D 轴向错开偏移"],
            ["开盖/抽拉净空包络", "工具盒上方留空可打开", "**未实现**", "基准 `0/96` 场景建模；`controller.py#L510` 抽屉为写死实验室固定点轨迹"],
            ["取用频率与防遮挡", "常用物品靠前减少挡路", "**未实现**", "基准 `0/96` 场景涉及频率；`demo.py#L197` 只按底盘路径最近抓取"],
            ["固定不可移动约束", "锁定路由器等设备位姿", "**未实现**", "基准 `0/96` 场景；`demo.py#L156` 仅将 YAML 容器加入视觉忽略框"],
            ["搬移先后与临时区", "计算腾挪顺序与缓冲区", "**未实现**", "单次拾取地面散落物直接放到容器，无桌面置换死锁求解"],
            ["多视角三维重建", "VGGT + 手机照片标定", "**未采用**", "依赖双吊顶相机透视单应映射，无三维点云重建流程"],
        ],
        [3.1, 3.6, 2.1, 7.8],
    )

    add_heading_2(doc, "4.2 原型仓库 `ai-storage-assistant` 现状盘点与关键发现")
    add_body(
        doc,
        "经代码审计 `Lingfengalg/ai-storage-assistant`（Commit `b7367163f2`，此前已通过 45 项 `pytest` 与 5 项前端 Vitest），"
        "团队已建成非常扎实的整数毫米工程框架（`models.py` 启用 `extra=\"forbid\"`、`geometry.py` 独立验证器、`store.py` SQLite `BEGIN IMMEDIATE` 乐观锁与幂等、"
        "`SceneViewer.tsx` Three.js 渲染及 RTX 4090 D 上 VGGT 30,000 点重建验证）。但对照立项书与交接案例，当前仓库存在 **4 个直接影响落地的代码缺口**：",
    )
    add_bullet(doc, "**物品录入与属性编辑链路未打通**：`docs/verification.md#L79` 已标明目前尚无新增物品路由，`/api/perception/capabilities` 返回 `available: False`。")
    add_bullet(doc, "**规则与功能空间字段空白**：`Item` 仅有 `category` 与 `movable`，缺少 `usage_freq`、`clearance_above_mm` 与结构化 `PreferenceRule`（区分 `LLM_DRAFT` 与 `USER_CONFIRMED`）。")
    add_bullet(doc, "**重要 Bug/冲突隐患——当前贪心顺序与高频取用相反**：`SceneViewer.tsx#L41` 相机在 `z=-1500` 望向 `+z`，即 `y=0` 为最靠近用户的**前缘**；而 `planning.py#L24-L43` 按“底面积从大到小”优先填 `y=0` 网格。这会导致**大尺寸低频工具盒自动抢占前排，高频小耳机反被挤到后排**。")
    add_bullet(doc, "**`Plan` 缺少 `steps` 搬移顺序**：目前仅输出目标 `placements`，无法说明“先挪走什么才能把工具盒移到后排”。")

    # ==================== 五、可落地的改造与 11 月前期节点联调方案 ====================
    add_heading_1(doc, "五、面向 `ai-storage-assistant` 的精准改造与 11 月联调方案")

    add_heading_2(doc, "5.1 逐文件代码接入蓝图（与立项书 A/B/C/D/E 五方向协同）")
    add_styled_table(
        doc,
        ["对应模块/文件", "负责方向", "具体改造内容（融合 TidyBot 经验与立项书要求）"],
        [
            [
                "`backend/app/models.py`",
                "**E（贺虹博）+ B/C**",
                "向后兼容扩展 `Item`（增加 `usage_freq`、`clearance_above_mm`、`category_source` 与 `visual_est`）；新增 `PreferenceRule`、`RuleConflict`、`MoveStep` 及 `Plan.mode`（`access_first`/`min_move`）。利用 `extra=\"forbid\"` 严防大模型脏数据入库。",
            ],
            [
                "`backend/app/store.py`",
                "**E（贺虹博）**",
                "借鉴 `openai_cache.py` 在 SQLite 新增 `llm_cache(cache_key, model, prompt_version, response_json)` 表取代 `pickle`；规则确认复用现有 `mutate()` 事务与 `expected_version` 版本控制。",
            ],
            [
                "`backend/app/main.py`",
                "**E（贺虹博）+ B（杜晟铭）**",
                "① 补齐 `POST /api/items` 与 `PATCH /api/items/{id}`（含尺度来源修改）；② 新增只读草案接口 `POST /api/rules/infer-draft`（调用 Qwen3-VL 先生成可读摘要+收缩类别词表+`LLM_DRAFT` 规则，并检出冲突 `RuleConflict`）；③ 新增 `POST /api/rules/confirm` 显式升级为 `USER_CONFIRMED`。",
            ],
            [
                "`backend/app/geometry.py` & `planning.py`",
                "**C（耿東轩）**",
                "① `fits()` 增加高度留空约束 `item.size.height + item.clearance_above_mm <= shelf.size.height`；② 在 `planning.py` 加入 `usage_freq` 靠前权重与 `min_move` 对比模式，并为后续替换 OR-Tools CP-SAT 与 Running Buffers 搬移 `steps` 保持 `validate_layout` 独立检验不变。",
            ],
            [
                "`frontend/src/components/SceneViewer.tsx` & `App.tsx`",
                "**D（郭瑞鑫）**",
                "① 在 `clearance_above_mm > 0` 物品上方绘制半透明“开盖净空包络盒”，冲突时高亮红色；② 增加“自然语言要求→审校 AI 规则草稿与冲突→一键确认→查看分步搬移指引”交互区；用 `export_openapi.py` + `npm run types:api` 自动同步 TS 类型。",
            ],
            [
                "`demo/` VGGT 管线",
                "**A（杨士杰）+ B（杜晟铭）**",
                "按 `docs/validation.md` 修订拍摄协议（带 A4 尺度卡与俯/仰拍，标定边与验证边分离），将点云拟合尺度与 `SAM 3` 实例统一转为 `x=右, y=后, z=上` 整数毫米后通过 `POST /api/items` 接入主系统。",
            ],
        ],
        [4.0, 2.8, 9.8],
    )

    add_heading_2(doc, "5.2 冲突与人机确认界面示例（对应交接第 5.3 节要求）")
    add_body(
        doc,
        "当模型常识（如 `R4`：“把耳机放在工具盒上更省空间”，`LLM_DRAFT`）与用户已确认功能需求（`R3`：“工具盒盖要打开，顶部留空 220 mm”，`USER_CONFIRMED`）或柜格净高发生冲突时："
        "界面应在三维视图中将工具盒顶部留空包络框高亮为红色，并在右侧冲突面板列出两条规则的**来源标签、冲突数值（220 mm vs 层高余量）**，提供两项可编辑动作："
        "（1）**一键拒绝 AI 建议 `R4`**，保留 `R3` 并由求解器把耳机排至桌面/柜格前排；"
        "（2）**手动调低留空高度或降级 `R3` 为软偏好**（仅当用户明确接受开盖前先取走耳机时触发）。",
    )

    # ==================== 六、开源知识与许可证合规核查 ====================
    add_heading_1(doc, "六、开源知识基础与全栈许可证合规核查")

    add_heading_2(doc, "6.1 GitHub 核心概念与四大开源协议对比")
    add_body(
        doc,
        "在开源协作中：**`README`** 负责架构、安装与快速入门；**`LICENSE`** 界定法律授权边界（无 LICENSE 默认保留全部版权，不可擅自商用或分发，如目前私有状态下的 `ai-storage-assistant`）；"
        "**`Issue`** 追踪缺陷与讨论（TidyBot 的 6 个已关闭 Issue 揭示了底盘未开源与无仿真器的关键限制）；**`Pull Request`** 管理代码评审与合入；"
        "**`Release`** 固化里程碑版本与下载产物；**`branch`** 隔离开发线，**`commit`** 的 SHA 哈希是科研复现唯一精确锚点（如 `c060278de5` 与 `b7367163f2`）。",
    )
    add_styled_table(
        doc,
        ["许可证", "阵营", "商用/修改闭源发布", "专利授权条款", "网络服务（SaaS）触发源码公开", "OSI 官方原文链接"],
        [
            ["**MIT**", "宽松型", "允许（需保留版权及许可声明）", "无明示", "否", "`https://opensource.org/license/mit`"],
            ["**Apache-2.0**", "宽松型", "允许（需保留声明/NOTICE 并标明修改）", "**有明确授权与报复终止**", "否", "`https://opensource.org/license/apache-2-0`"],
            ["**GPL-3.0**", "强传染型", "**禁止闭源分发**（衍生软件须整体以 GPL-3.0 开源）", "有明确授权", "否（仅软件副本分发触发）", "`https://opensource.org/license/gpl-3-0`"],
            ["**AGPL-3.0**", "网络传染型", "**禁止闭源分发及闭源云托管**", "有明确授权", "**是（通过网络提供服务即触发源码公开）**", "`https://opensource.org/license/agpl-3-0`"],
        ],
        [2.2, 2.0, 3.6, 2.4, 2.8, 3.6],
    )

    add_heading_2(doc, "6.2 TidyBot 关联依赖及 MARS 自有技术栈实测许可核查")
    add_body(
        doc,
        "以下结论均通过直接访问各仓库原始 `LICENSE` 文件与 PyPI 元数据实地核验，**特别提醒区分代码许可、模型权重条款与外部 API 服务条款**：",
    )
    add_styled_table(
        doc,
        ["所属栈", "组件名称", "核验到的原始协议 / 条款", "阅读借鉴", "复制/修改发布与网络提供服务注意事项"],
        [
            ["TidyBot", "`jimmyyhwu/tidybot` & `CLIP`", "**MIT License**", "允许", "保留原版权与 MIT 声明即可，支持改写、闭源分发与部署网络服务。"],
            ["TidyBot", "ViLD (`tensorflow/tpu`) & `openai-python`", "**Apache-2.0**", "允许", "需保留 Apache 2.0/NOTICE 并标注代码改动；预训练权重需同时关注数据集协议。"],
            ["TidyBot", "`fpdf2`（位于 `server/requirements.txt`）", "**LGPL-3.0（弱传染）**", "允许", "**严禁未隔离直接静态捆绑源码**；MARS 无需 PDF 打印，切勿将该依赖混入 MARS。"],
            ["TidyBot", "`Mobile_Manipulation_Dev` & OpenAI 服务", "前者**未开源**；后者受 **OpenAI 服务条款**约束", "有限", "OpenAI 输出可商用但禁止用于训练竞品模型；`text-davinci-003` 已停服。"],
            ["**MARS 栈**", "**`VGGT`** (`facebookresearch/vggt`)", "**自定义 VGGT License**（v1, 2025-07-29）", "允许", "**非标准 MIT/Apache！** 含 Acceptable Use Policy 及**论文必须署名致谢条款**；商业部署须单独申请/核对商业权重（如 `VGGT-1B-Commercial`）。"],
            ["**MARS 栈**", "**`SAM 3`** (`facebookresearch/sam3`)", "**自定义 SAM License**（2025-11-19）", "允许", "**非 SAM 2 的 Apache-2.0！** 含**学术发表必须致谢**、禁止逆向提取及严格出口管制/军事排除条款。"],
            ["**MARS 栈**", "**`Qwen3-VL`** & **`OR-Tools`**", "**Apache-2.0**", "允许", "商业与 SaaS 友好，保留版权/NOTICE 与修改说明即可（另需核对模型权重附属使用规范）。"],
            ["**MARS 栈**", "**`Open3D`** & **`Trimesh`**", "**MIT License**", "允许", "极其宽松，保留原版权与 MIT 声明即可。"],
        ],
        [1.8, 3.6, 3.4, 1.4, 6.4],
    )

    # ==================== 七、核心可追溯证据清单（汇报备查） ====================
    add_heading_1(doc, "七、核心证据溯源清单（现场核查索引）")
    add_styled_table(
        doc,
        ["核验对象", "精确文件 / 位置 / 链接", "关键结论"],
        [
            ["TidyBot 代码仓库", "`github.com/jimmyyhwu/tidybot` (`c060278de5`)", "13 commits，仅 `main` 分支，0 Tag/Release，6 Closed Issues，MIT 协议"],
            ["离线总结与在线查表", "`server/summarization.ipynb#L260-L370`; `server/demo.py#L65,L235`", "在线控制循环无 LLM 调用，依赖离线生成的 `preferences/*.yml`"],
            ["视觉检测与词表收敛", "`server/vild.py#L413-L424`; `server/object_detector_server.py#L24-L48`; 论文 Table 7", "ViLD 负责地面 `object` 定位；CLIP 在总结类别词表下达 95.5% 准确率"],
            ["2D 路径与缺失约束", "`server/occupancy_map.py#L15-L113`; `server/demo.py#L255-L262`", "仅 2D 平面避障与 1D 茶几/沙发错开偏移，无 3D 尺寸/开盖/频次约束"],
            ["官方基准缓存复现", "`verification/verify_benchmark_cache.py` & `official_cache_benchmark_log.txt`", "821 条缓存 100% 命中，复现 91.2% / 78.5% / 45.6% / 97.5% 及 9 真机 YAML"],
            ["桌面对比原型（非官方）", "`verification/mars_rule_grounding_demo.py` & `mars_self_constructed_demo_log.txt`", "自建验证了 `IMMOBILE`/`CLEARANCE_ABOVE`/`ACCESS_ZONE`、冲突 `C1` 与 3 步搬移顺序"],
            ["MARS 原型现状与缺口", "`ai-storage-assistant` (`b7367163f2`): `models.py`, `planning.py`, `SceneViewer.tsx`", "整数毫米/事务/Three.js 已成体系；缺录入路由、规则结构、开盖净空及高频前排权重"],
            ["MARS 栈协议实测", "`VGGT/LICENSE.txt`, `sam3/LICENSE`, `Qwen3-VL/LICENSE`, `or-tools/LICENSE`", "已直接核验原文，重点标记 VGGT 与 SAM 3 的自定义协议与论文致谢要求"],
        ],
        [3.4, 6.2, 7.0],
    )

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(OUT_PATH))
    print(f"Successfully generated: {OUT_PATH} ({OUT_PATH.stat().st_size} bytes)")


if __name__ == "__main__":
    build_document()

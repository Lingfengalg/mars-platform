"""
构建详尽版正式团队周报 Word（自然平实工程口吻，含各方向实测表与高清配图）：
deliverables/MARS项目周报_20261207-20261213.docx
"""

from __future__ import annotations

import re
from pathlib import Path
from docx import Document
from docx.shared import Pt, RGBColor, Cm, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn, nsdecls

RESEARCH_ROOT = Path(__file__).resolve().parents[1]
PROTO_ROOT = Path(__file__).resolve().parents[2] / "ai-storage-assistant"
FIGS_DIR = RESEARCH_ROOT / "verification" / "report_figs_20261213"
OUT_DOCX = RESEARCH_ROOT / "deliverables" / "MARS项目周报_20261207-20261213.docx"

NAVY = RGBColor(0x1B, 0x36, 0x5D)
SLATE = RGBColor(0x2B, 0x54, 0x7E)
DARK = RGBColor(0x1F, 0x29, 0x37)
MUTED = RGBColor(0x52, 0x60, 0x6D)
WARN_TEXT = RGBColor(0x92, 0x40, 0x0E)
GREEN_TEXT = RGBColor(0x16, 0x65, 0x34)
RED_TEXT = RGBColor(0x99, 0x1B, 0x1B)


def set_run_font(run, font_name="微软雅黑", east_asia="微软雅黑", size_pt=10.0, bold=False, color=DARK, italic=False):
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


def add_rich(p, text: str, size=10.0, color=DARK, bold=False):
    pat = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`)")
    for part in pat.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            inner = part[2:-2]
            for sub in re.split(r"(`[^`]+`)", inner):
                if not sub:
                    continue
                if sub.startswith("`") and sub.endswith("`"):
                    r = p.add_run(sub[1:-1])
                    set_run_font(r, "Consolas", "微软雅黑", max(8.5, size - 0.5), True, color)
                else:
                    r = p.add_run(sub)
                    set_run_font(r, size_pt=size, bold=True, color=color)
        elif part.startswith("`") and part.endswith("`"):
            r = p.add_run(part[1:-1])
            set_run_font(r, "Consolas", "微软雅黑", max(8.5, size - 0.5), bold, SLATE if not bold else color)
        else:
            r = p.add_run(part)
            set_run_font(r, size_pt=size, bold=bold, color=color)


def shade_cell(cell, hex_color: str):
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>')
    cell._tc.get_or_add_tcPr().append(shd)


def set_cell_margins(cell, top=75, bottom=75, left=100, right=100):
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = parse_xml(
        f'<w:tcMar {nsdecls("w")}>'
        f'<w:top w:w="{top}" w:type="dxa"/>'
        f'<w:bottom w:w="{bottom}" w:type="dxa"/>'
        f'<w:left w:w="{left}" w:type="dxa"/>'
        f'<w:right w:w="{right}" w:type="dxa"/>'
        f'</w:tcMar>'
    )
    tcPr.append(tcMar)


def add_banner(doc, title: str, subtitle: str, note: str):
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    shade_cell(cell, "1B365D")
    set_cell_margins(cell, top=160, bottom=160, left=200, right=200)
    cell._tc.get_or_add_tcPr().append(
        parse_xml(
            f'<w:tcBorders {nsdecls("w")}><w:top w:val="none"/><w:left w:val="none"/>'
            f'<w:bottom w:val="none"/><w:right w:val="none"/></w:tcBorders>'
        )
    )
    p1 = cell.paragraphs[0]
    p1.paragraph_format.space_before = Pt(0)
    p1.paragraph_format.space_after = Pt(4)
    set_run_font(p1.add_run(title), size_pt=15.0, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))

    p2 = cell.add_paragraph()
    p2.paragraph_format.space_before = Pt(0)
    p2.paragraph_format.space_after = Pt(3)
    set_run_font(p2.add_run(subtitle), size_pt=9.6, color=RGBColor(0xD9, 0xE6, 0xF5))

    p3 = cell.add_paragraph()
    p3.paragraph_format.space_before = Pt(2)
    p3.paragraph_format.space_after = Pt(0)
    set_run_font(p3.add_run(note), size_pt=9.2, color=RGBColor(0xFD, 0xE6, 0x8A))

    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(4)


def add_h1(doc, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(13)
    p.paragraph_format.space_after = Pt(5)
    p.paragraph_format.keep_with_next = True
    p._p.get_or_add_pPr().append(
        parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="8" w:space="3" w:color="1B365D"/></w:pBdr>')
    )
    set_run_font(p.add_run(text), size_pt=12.5, bold=True, color=NAVY)


def add_h2(doc, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(9)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    set_run_font(p.add_run(text), size_pt=11.0, bold=True, color=SLATE)


def add_h3(doc, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.keep_with_next = True
    set_run_font(p.add_run(text), size_pt=10.2, bold=True, color=DARK)


def add_body(doc, text: str, size=9.8):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(1.5)
    p.paragraph_format.space_after = Pt(4.5)
    p.paragraph_format.line_spacing = 1.4
    add_rich(p, text, size=size)


def add_bullet(doc, text: str, size=9.6):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(1.2)
    p.paragraph_format.space_after = Pt(2.8)
    p.paragraph_format.line_spacing = 1.38
    p.paragraph_format.left_indent = Cm(0.65)
    p.paragraph_format.first_line_indent = Cm(-0.35)
    set_run_font(p.add_run("• "), size_pt=size, bold=True, color=SLATE)
    add_rich(p, text, size=size)


def add_box(doc, title: str, lines: list[str], bg="EEF4FB", border="2B547E", title_color=NAVY):
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    shade_cell(cell, bg)
    set_cell_margins(cell, top=90, bottom=90, left=150, right=130)
    cell._tc.get_or_add_tcPr().append(
        parse_xml(
            f'<w:tcBorders {nsdecls("w")}>'
            f'<w:top w:val="none"/><w:right w:val="none"/><w:bottom w:val="none"/>'
            f'<w:left w:val="single" w:sz="20" w:space="0" w:color="{border}"/>'
            f'</w:tcBorders>'
        )
    )
    p0 = cell.paragraphs[0]
    p0.paragraph_format.space_before = Pt(0)
    p0.paragraph_format.space_after = Pt(3)
    add_rich(p0, f"**{title}**", size=9.8, color=title_color)
    for idx, ln in enumerate(lines):
        p = cell.add_paragraph()
        p.paragraph_format.space_before = Pt(1)
        p.paragraph_format.space_after = Pt(2 if idx < len(lines) - 1 else 0)
        p.paragraph_format.line_spacing = 1.36
        add_rich(p, ln, size=9.4, color=DARK)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(3)


def add_table(doc, headers: list[str], rows: list[list[str]], col_widths_cm: list[float] | None = None, font_size=8.5):
    tbl = doc.add_table(rows=len(rows) + 1, cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.style = "Table Grid"
    for c_idx, h in enumerate(headers):
        cell = tbl.rows[0].cells[c_idx]
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        shade_cell(cell, "1B365D")
        set_cell_margins(cell, top=65, bottom=65, left=75, right=75)
        if col_widths_cm:
            cell.width = Cm(col_widths_cm[c_idx])
        p = cell.paragraphs[0]
        p.paragraph_format.space_before = Pt(1)
        p.paragraph_format.space_after = Pt(1)
        p.paragraph_format.line_spacing = 1.15
        add_rich(p, h, size=font_size, color=RGBColor(0xFF, 0xFF, 0xFF), bold=True)

    for r_idx, row in enumerate(rows):
        for c_idx, val in enumerate(row):
            cell = tbl.rows[r_idx + 1].cells[c_idx]
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            if r_idx % 2 == 1:
                shade_cell(cell, "F4F7FA")
            set_cell_margins(cell, top=60, bottom=60, left=75, right=75)
            if col_widths_cm:
                cell.width = Cm(col_widths_cm[c_idx])
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(1)
            p.paragraph_format.line_spacing = 1.22
            add_rich(p, val, size=font_size, color=DARK)

    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(4)


def add_figure(doc, img_path: Path, caption: str, width_inches: float = 6.2):
    p_img = doc.add_paragraph()
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_img.paragraph_format.space_before = Pt(4)
    p_img.paragraph_format.space_after = Pt(2.5)
    p_img.paragraph_format.keep_with_next = True
    p_img.add_run().add_picture(str(img_path), width=Inches(width_inches))

    p_cap = doc.add_paragraph()
    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_cap.paragraph_format.space_before = Pt(0)
    p_cap.paragraph_format.space_after = Pt(6.5)
    set_run_font(p_cap.add_run(caption), size_pt=8.8, color=MUTED, italic=True)


def add_page_footer(doc):
    for section in doc.sections:
        footer = section.footer
        p = footer.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        set_run_font(p.add_run("MARS 项目周报（第 2 周：2026-12-07 至 2026-12-13）"), size_pt=8.2, color=MUTED)


def main():
    doc = Document()
    for s in doc.sections:
        s.top_margin = Cm(1.8)
        s.bottom_margin = Cm(1.8)
        s.left_margin = Cm(1.9)
        s.right_margin = Cm(1.9)
    add_page_footer(doc)

    add_banner(
        doc,
        "MARS 项目周报（第 2 周：2026 年 12 月 7 日 — 12 月 13 日）",
        "项目名称：MARS 多模态感知与三维重建智能收纳系统（北京邮电大学 2026 级雏雁计划）",
        "指导教师：鲁鹏 副教授  |  团队成员：贺虹博、杨士杰、杜晟铭、耿東轩、郭瑞鑫  |  汇报周期：视觉攻坚阶段第 2–3 检查点汇总",
    )

    # 一、本周总体进展摘要
    add_h1(doc, "一、本周总体进展摘要")
    add_body(
        doc,
        "上周完成五个开源项目调研并确定视觉攻坚三周路线后，本周全组在点云重建、物体分割、多模态物理属性、尺度标定以及点云到简化三维几何五个模块上均取得了可复现的代码与实验结果。其中原 C 方向（多模态物理属性）同学在完成第一阶段实测并整理完整移交包后，本周转岗推进下游“点云 → 简化三维 CAD”模块并完成了核心算法验证。目前各单点模块均已跑通基准测试，下周工作重点将转向“统一拍摄无压缩真实柜格原图”和“全链路端到端串联与毫米级误差实测”。",
    )

    add_table(
        doc,
        ["方向", "本周主要完成内容", "关键量化结果", "当前阻塞与缺口"],
        [
            [
                "A：点云重建",
                "完成 7 张真实木柜照片（`scene_v2`）上的 VGGT-1B 与 COLMAP 4.2.1 同机实测对比，并补全 4090 D 四模型合成柜格基准",
                "真柜 7 帧：VGGT 前向 18.1s、145.8 万点、投影覆盖率 **94.7%**；COLMAP 上采样后 130s、8,533 点、覆盖率 **20.5%**（差 4.6 倍）",
                "实拍图为 `210×280` 微信压缩无 EXIF 图；点云与逐图参数尚未下发给 D 与几何方向",
            ],
            [
                "B：物品分割（杜晟铭）",
                "在 BOP-HOPE 验证集 40 帧（600 个有效可见实例）上完成 SAM 2 自动撒点、GroundingDINO + SAM 2、FastSAM 同口径对比",
                "文本提示（DINO + SAM 2）候选 704、精度 **75.4%**、召回 **88.5%**、平均 IoU **0.899**（较无提示精度翻倍、每帧多余降至 2–8 个）",
                "待统筹下发带编号的真实 `scene_v1` 原图及 A 的逐图点图以验证跨视角同号",
            ],
            [
                "几何转换：点云 → 三维 CAD",
                "明确 CAD 四层级定义，纯 numpy 实现并验证 L2（有向包围盒 + 六面平面精修 + 曲面跳过 + 三轴标定 + STL 导出）",
                "噪声 σ=1.5 mm 下方块误差从 +9 mm 压至 **0.2 mm**；BOP 单视角 **0.99%**、八视角 **1.99%**；STL 回读偏差 **0.000000 mm**",
                "需组会拍板范围定在 L2 + L2.5（柜体参数化）；缺真实柜格点云与 B 的实例掩码",
            ],
            [
                "C：多模态属性（阶段移交）",
                "完成 4 候选评估、Prompt P1→P1.1 迭代（清零格式矛盾）、`qwen3-vl-plus` 8 次实测与 ChatGPT 网页对照，整理全部移交资产",
                "P1.1 清零自相矛盾与来源误标；定位两模型镜像失败（过度自信编造油膜 vs 过度保守 4/8 无法判断）与换 Prompt 形状翻转",
                "原负责同学转岗，需尽快定接手人；缺本地开源模型 4090 D 实测、多模型 API 与判错口径",
            ],
            [
                "D：尺度标定",
                "完成三臂不等长标定物水密 STL（`120×90×60 mm`）、打印作业单、卡尺复测表、收尾三路线及严格分离的误差计算口径与模板",
                "STL 包围盒 `120×90×70 mm`、体积 `25,968 mm³`、332 面（watertight）；误差口径严格隔离标定边与验算边，不虚构数字",
                "3D 打印送打回件、游标卡尺借调、`scene_v2` 原图与 A 点云文件均尚未到位",
            ],
        ],
        col_widths_cm=[2.6, 5.2, 5.2, 4.2],
        font_size=8.2,
    )

    # 二、各方向本周详细工作与实测结果
    add_h1(doc, "二、各方向本周详细工作与实测结果")

    # 2.1 方向 A
    add_h2(doc, "1. 方向 A（照片转三维点云）：真柜 VGGT 与 COLMAP 对比及 4090 D 多模型摸底")
    add_body(
        doc,
        "本周点云重建方向围绕两组互补实验推进：一方面在本地 RTX 5060 8 GB 笔记本上，使用实拍的 7 张木质柜格照片（`scene_v2`，分辨率 `210×280`，无 EXIF）对前馈大模型 **VGGT-1B** 与传统几何管线 **COLMAP 4.2.1** 进行了同数据、同机器实测对比；另一方面结合校内 RTX 4090 D 上跑通的 4 个前馈模型合成柜格基准，梳理了现阶段各模型的优缺点与边界。",
    )

    add_h3(doc, "1.1 真实木柜 7 帧实测：VGGT-1B 与 COLMAP 4.2.1 对比")
    add_body(
        doc,
        "实验将同一组 7 张柜格照片分别输入 COLMAP 4.2.1 CLI（`SIMPLE_RADIAL` 单相机无先验）与官方 VGGT-1B（bf16 聚合器 + fp32 预测头，`crop` 缩至 `518×518`）。为量化“缺失面”情况，将各自生成的稠密点云按对应相机参数投影回 7 张输入图，统计柜格像素被有效点覆盖的比例（覆盖率越高代表空洞越少）。",
    )

    add_table(
        doc,
        ["对比项", "COLMAP 4.2.1", "VGGT-1B（bf16 + crop）"],
        [
            [
                "能否跑通",
                "原生 `210×280` 失败（全库 325 匹配、仅 9 对达标）；改为 4× 上采样 + DSP-SIFT + 放宽阈值后 7/7 帧注册",
                "原生分辨率直接跑通，7/7 帧一次前向完成",
            ],
            [
                "耗时（7 张）",
                "约 **130 s**（特征 4.7 + 匹配 0.6 + 建图 0.2 + 去畸变 0.2 + PatchMatch 稠密 **121.9** + 融合 2.4）",
                "前向推理 **18.1 s**（含权重加载约 28 s），峰值显存 4.23–5.24 GB",
            ],
            [
                "点云规模",
                "稀疏 373 点 / 稠密 **8,533 点**",
                "原始 147.8 万点，滤背景后 **145.8 万点**",
            ],
            [
                "逐视角投影覆盖率",
                "均值 **20.5%**（19.3%–21.3%）；仅覆盖前框、层板前沿和局部背板，约 80% 柜格像素无点，侧板几乎全空",
                "均值 **94.7%**（86.5%–100%）；两格内壁、背板和层板连续铺满，主要缺口在格角与最右侧",
            ],
            [
                "所需最少张数",
                "4 张仅能出 64 个稀疏点、稠密不可用；至少需 7 张才出可看稠密结果",
                "4 张即可出 83.4 万点、覆盖率 **90.9%**；增至 7 张覆盖率提升 3.8 个百分点（边际收益递减）",
            ],
            [
                "相机参数与尺度",
                "需指定相机模型，无 EXIF 时估焦 `f≈798.8 px @840`（折合原图 199.7 px），相对尺度",
                "直接预测每帧 `3×3` 内参与外参（`fx≈676–696 px @518`，折合原图 274 px），相对尺度",
            ],
        ],
        col_widths_cm=[3.2, 7.0, 7.0],
        font_size=8.3,
    )

    add_table(
        doc,
        ["输入张数", "VGGT 点数（滤背景）", "VGGT 投影覆盖率", "COLMAP 稀疏点数", "COLMAP 稠密点数"],
        [
            ["4 张", "83.4 万", "90.9%", "64", "不可用"],
            ["5 张", "104.7 万", "93.5%", "104", "未建稠密"],
            ["6 张", "125.8 万", "94.3%", "—", "未建稠密"],
            ["7 张", "145.8 万", "94.7%", "373", "8,533"],
        ],
        col_widths_cm=[2.6, 3.8, 3.6, 3.6, 3.6],
        font_size=8.3,
    )

    add_figure(doc, FIGS_DIR / "dec13_1_image1.png", "图 1：方向 A 实测使用的 scene_v2 柜格输入照片（img01–img07，210×280 微信压缩图，无 EXIF）", 5.8)
    add_figure(doc, FIGS_DIR / "dec13_1_image2.png", "图 2：COLMAP 与 VGGT 在 7 个视角上的逐视角投影覆盖率对比（均值 20.5% vs 94.7%）", 6.2)
    add_figure(doc, FIGS_DIR / "dec13_1_image3.png", "图 3：同视角并排对比（左：输入 img03；中：COLMAP 稠密 8,533 点；右：VGGT 145.8 万点）", 6.3)
    add_figure(doc, FIGS_DIR / "dec13_1_image4.png", "图 4：三视角点云展开对比（上排 COLMAP，下排 VGGT；COLMAP 缺失侧板，VGGT 左视图可见多层帘幕状伪面）", 6.3)

    add_body(
        doc,
        "实测中我们把“完整度”和“几何准确性”分开评估，总结出三条重要发现：第一，`210×280` 微信压缩图对传统 SfM 过于苛刻，弱纹理与重复木纹导致 PatchMatch 稠密阶段耗时占 94% 仍被大量剔除；第二，VGGT 覆盖完整度领先 4.6 倍，但侧视图（图 4 下排中）出现了明显的**多层帘幕状伪面**，且官方 `crop` 模式裁掉了竖图上下各 12.5%（本次只建出两格；若换 `pad` 补白模型会把白边当成墙面导致点云更碎）；第三，无 EXIF 条件下 VGGT 与 COLMAP 估计的焦距相差约 37%，后续像素与三维点反查必须统一基于同一套标定或 EXIF 参数，不可混用。",
    )

    add_h3(doc, "1.2 校内 RTX 4090 D 四模型合成柜格对比补充")
    add_body(
        doc,
        "配合校内 RTX 4090 D（24 GB）上的 8 视角合成柜格基准（640×480，地面平放标准 A4 纸 `210×297 mm`，柜格内宽 880 mm、前高 710 mm，严格采用 A4 标定边与柜体验算边分离口径），四个前馈模型表现汇总如下：小模型 `DA3-BASE` 因右侧柜壁严重重影（跨视角同角误差 18.53%）已直接淘汰；**VGGT-1B**（8 帧 14.9 s / 6.7 GB）跨图柜角最稳（误差 0.43%，且有商用友好权重）；**DA3-LARGE-1.1**（8 帧 6.2 s / 4.5 GB）速度最快、A4 校准后柜宽与柜高误差仅 0.5%–0.8%（权重为 CC BY-NC 4.0，尚未测 `use_ray_pose=True`）；**MapAnything**（Apache 2.0）不放参照物裸猜绝对尺度偏差达 +172%（猜出 2396 mm），再次证实物理标定物不可或缺。最终主用模型待无压缩真实柜格原图到位后，在 4090 D 上同批重跑 VGGT-1B、DA3-LARGE-1.1 与 MapAnything 再正式拍板。",
    )
    add_figure(
        doc,
        PROTO_ROOT / "role_a_recon" / "outputs" / "comparison_4models_8views.png",
        "图 5：校内 RTX 4090 D 上 8 视角合成柜格的正视点云对比（从左到右：真值 GT / VGGT-1B / MapAnything / DA3-LARGE-1.1）",
        6.3,
    )

    # 2.2 方向 B
    add_h2(doc, "2. 方向 B（物品分割与跨视角标注｜杜晟铭）：BOP-HOPE 40 帧三方法实测与选型")
    add_body(
        doc,
        "本周 B 方向在公开家居物品数据集 **BOP-HOPE 验证集**（10 个场景 × 4 帧 = 40 帧，分辨率 `1920×1080`，每帧平均 15 个真值实例，共 600 个有效可见实例）上，基于校内 RTX 4090 D（0.5 卡配额、PyTorch 2.15 + CUDA 13.2、SAM 2 tiny 权重）完成了三种主流分割方法的同口径实测。评测直接使用数据集自带的 `mask_visib`（只含可见区域，与我们不脑补遮挡区的口径一致），按贪心匹配 `IoU ≥ 0.5` 一对一统计精度、召回、平均 IoU 与每帧多余误检数。",
    )

    add_table(
        doc,
        ["分割方法", "总候选数", "匹配 GT 数", "精度 (P)", "召回 (R)", "平均 IoU", "IoU ≥ 0.90 占比", "每帧多余数"],
        [
            ["SAM 2 自动撒点（无提示）", "1,502", "526", "35.0%", "87.7%", "0.880", "58%", "16–26"],
            ["**GroundingDINO（文本提示）+ SAM 2**", "**704**", "531", "**75.4%**", "**88.5%**", "**0.899**", "**64%**", "**2–8**"],
            ["FastSAM（轻量高速）", "2,604", "575", "22.1%", "95.8%", "0.861", "44%", "26–52"],
        ],
        col_widths_cm=[4.8, 1.7, 1.8, 1.6, 1.6, 1.7, 2.1, 1.9],
        font_size=8.3,
    )

    add_figure(doc, FIGS_DIR / "dec13_4_image1.jpg", "图 6：SAM 2 自动撒点在 BOP-HOPE 同帧输出（40+ 候选，含大量沙发、背景与包装图案重复切分）", 5.9)
    add_figure(doc, FIGS_DIR / "dec13_4_image2.jpg", "图 7：GroundingDINO 文本提示 + SAM 2 同帧输出（候选收窄至 17 个，背景误检基本消除）", 5.9)
    add_figure(doc, FIGS_DIR / "dec13_4_image3.jpg", "图 8：FastSAM 同帧输出（召回最高但切分最碎，候选达 65+ 个）", 5.9)

    add_body(
        doc,
        "实验给出了非常清晰的选型结论：**推荐使用 GroundingDINO（文本提示）+ SAM 2 作为主用分割组合**。具体来看：仅加入一句 6 类场景词表（`box. bottle. can. bag. package. cup.`），总候选数便从 1,502 降至 704（仅比 600 个真值多 17%），精度从 35.0% 翻倍至 **75.4%**，同时召回保持 **88.5%** 未受损，平均 IoU 升至 **0.899**。对比实验中尝试过仅靠后处理“剔除嵌套掩码”，只将 SAM 2 冗余减少了 27%（1502 → 1089），证明多余候选主要来自把非物体背景切成了目标，单纯后处理无法根治，必须依靠语义先验。FastSAM 单帧仅需 0.1–0.3 s（约为 SAM 2 的 10 倍速）且召回最高（95.8%），但候选达真值 4.3 倍，定位为实时预览或高召回兜底。",
    )
    add_body(
        doc,
        "落地约束方面也已明确四条操作规则：词表只列当前场景可能出现的 5–10 个高频类别，禁止把真值尺寸或真值类别数量写进提示词以免泄题；`box_threshold` 从 0.25 起调，每次只调一个参数；模型只产出候选轮廓，跨图 `item_xx` 编号、遮挡等级与最终审核仍保留复核环节。此外，B 方向还记录并修复了两处环境问题（SAM 2 配置文件名 `sam2_hiera_t` 与权重名 `sam2_hiera_tiny.pt` 不一致导致的 `MissingConfigException`，以及 `pip install -e` 在目录改名后失效），避免全组重复踩坑。",
    )

    # 2.3 几何转换方向（点云 -> 三维 CAD）
    add_h2(doc, "3. 几何转换方向（点云 → 三维 CAD）：确立四层级口径并完成 L2 核心算法")
    add_body(
        doc,
        "由于下游收纳排布规划（CP-SAT）和前端三维展示都需要把离散点云转换成可计算碰撞的简化几何模型，原 C 方向负责同学在完成多模态首阶段验证并打包移交材料后，本周转岗专攻“点云 → 三维 CAD”模块，交付了完全基于纯 `numpy`（不依赖 GPU、Open3D 或任何商业 CAD 软件）的独立代码包 `mars_l2` 及全套可复现自检基准。",
    )

    add_h3(doc, "3.1 明确「三维 CAD」四个层级与本项目范围建议")
    add_table(
        doc,
        ["层级", "输出形态", "可行性与工作量", "对 MARS 收纳规划器的价值", "建议定位"],
        [
            ["L1", "三角网格（Poisson / TSDF）", "成熟，约半天", "低：散乱网格不能直接用于装箱碰撞计算", "仅作可视化参考"],
            ["**L2**", "**有向包围盒（OBB）+ 平面精修 + 朝向 + 支撑面**", "**本周已完成并验证**", "**高：正是规划器所需的长宽高、朝向与底面**", "**核心必做（已完成）**"],
            ["**L2.5**", "**柜体参数化（内宽/内深/层板高度/入口净空）**", "基于平面拟合，约 1 周", "**极高：直接定义收纳可用空间边界**", "**下周主攻**"],
            ["L3", "B-rep 实体（带边/面/曲面的封闭体）", "脆弱，需数月", "低：规划算法用不到曲面拓扑", "有余力再探索"],
            ["L4", "参数化特征树（草图 + 拉伸 + 约束）", "研究级，需设计意图", "无：扫描点云里不存在设计约束意图", "明确不做"],
        ],
        col_widths_cm=[1.5, 4.6, 3.1, 4.8, 3.2],
        font_size=8.2,
    )

    add_h3(doc, "3.2 L2 核心算法与实测精度")
    add_body(
        doc,
        "核心算法 `l2_obb.py`（约 450 行）采用五步流程：估算点距中位数 → 去噪与体素均值降采样 → PCA 求主轴并尝试 10° 阈值内吸附世界轴 → 极值初估包围盒 → **六面中位数平面精修与角点支撑判据**。其中第 5 步是精度突破关键：极值（min/max）在点云存在噪声时必然把每条边向外推出约 3σ（实测偏大 8–9 mm）；改用各面上点投影的中位数迭代 4 轮后，随机噪声被无偏抵消。同时为防止中位数把圆柱、球体等凸曲面强行“缩瘪”（实测会缩掉 6 mm），算法检查包围盒 8 个角点附近是否有实点支撑，对低支撑的曲面物体自动跳过精修、保持偏大 2 mm 左右的安全保守估计。导出的 12 面 STL 经独立回读校验，偏差为 **0.000000 mm**。",
    )

    add_table(
        doc,
        ["合成测试场景（真值 210×65×45 mm）", "精修前误差 (mm)", "精修后误差 (mm)", "自动诊断输出"],
        [
            ["无噪声理想点云", "0 / 0 / 0", "0 / 0 / 0", "6/6 面可见"],
            ["高斯噪声 σ=0.5 mm", "+2.6 / +2.0 / +1.8", "**+0.1 / −0.0 / +0.0**", "6/6 面可见"],
            ["高斯噪声 σ=1.5 mm", "+8.4 / +9.3 / +8.8", "**+0.2 / −0.1 / +0.2**", "6/6 面可见"],
            ["背面缺失 30%（模拟单侧遮挡）", "+1.5 / −10.6 / +2.0", "+0.1 / **−11.6** / +0.0", "自动告警：Y 方向一侧无点"],
            ["水平斜放 15°", "+2.0 / +3.0 / +2.3", "**0 / 0 / 0**", "自动识别未吸附，偏转 15.3°"],
            ["稀疏采样（1/8 点数）", "+1.6 / +2.4 / +2.6", "**+1.4 / +0.1 / +0.1**", "6/6 面可见"],
            ["圆柱（r=40, h=100 mm）", "强行精修会缩 6 mm", "**+2.0 / +2.4 / +2.2**", "角点支撑低，自动跳过精修"],
            ["球体（r=40 mm）", "—", "**+1.2 / +0.3 / +0.1**", "角点支撑低，自动跳过精修"],
        ],
        col_widths_cm=[5.2, 3.6, 3.8, 4.6],
        font_size=8.2,
    )

    add_table(
        doc,
        ["BOP 模拟物体", "视角数", "噪声水平", "真值尺寸 (mm)", "估计尺寸 (mm)", "平均相对误差", "体积膨胀", "是否精修"],
        [
            ["方块 210×65×45", "1 视角", "σ=0.5", "210.1×65.2×45.5", "211.7×66.1×45.9", "**0.99%**", "+3.0%", "是"],
            ["方块 210×65×45", "1 视角", "σ=1.5", "210.1×65.2×45.5", "215.0×67.8×47.1", "3.28%", "+10.2%", "是"],
            ["方块 210×65×45", "3 视角", "σ=0.5", "210.1×65.2×45.5", "210.0×66.1×45.9", "**0.82%**", "+2.4%", "是"],
            ["方块 210×65×45", "8 视角", "σ=1.5", "210.1×65.2×45.5", "209.8×65.0×48.0", "**1.99%**", "+4.9%", "是"],
            ["水杯 r38 h90", "1 视角", "σ=0.5", "91.4×77.7×76.2", "92.5×76.2×76.2", "**1.00%**", "−0.7%", "跳过"],
            ["圆柱 r40 h100", "1 视角", "σ=0.5", "100.2×80.1×80.0", "101.9×78.4×30.7", "21.84%", "−61.8%", "跳过"],
            ["圆柱 r40 h100", "8 视角", "σ=0.5", "100.2×80.1×80.0", "102.3×83.3×83.2", "**3.35%**", "+10.4%", "跳过"],
        ],
        col_widths_cm=[2.6, 1.4, 1.5, 2.7, 2.7, 2.0, 1.9, 1.4],
        font_size=8.0,
    )

    add_body(
        doc,
        "此外，该方向还完成了三轴尺度标定自检（将各向异性误差从 4.1 mm 降至 0.7 mm）、Redwood 公开三维数据集可用性调查（12,000+ 扫描中仅 438 个含 `.ply` 文件且收纳类仅剩垃圾桶，证实不可直接替代自采柜格数据），并记录和修复了 6 项工程缺陷（含 PLY 结构化写入导致 213 mm 往返偏差、单视角 PCA 朝向偏斜导致体积膨胀 15%、角点判定半径未随噪声自适应等）。基准实验揭示了一个直接指导拍摄的规律：方块类物体能拍到三个面即可定尺寸（0.99%），但**看不见的那一维（如圆柱背面仅拍一侧时深度只剩 30.7/80 mm）任何纯几何算法都无法凭空补回**，必须通过告警标为不可信并依赖多角度补拍或 C 方向的形状对称先验。",
    )

    # 2.4 方向 C
    add_h2(doc, "4. 方向 C（多模态识别与物理属性）：首阶段实测结论与资产移交")
    add_body(
        doc,
        "在转岗前，C 方向完成了 4 个候选模型评估（实测 `qwen3-vl-plus` 8 次、单次耗时 13.5–16.9 s，对比 ChatGPT 网页版 1 次；另完成 Qwen3-VL / GLM-4.5V / Gemini 三段视觉架构说明），并将结构化输出 `vlm_schema.json`（8 个核心收纳字段均要求 `value / evidence / source_type` 三件套 + `unknown_reason`）与提示词从 P1 迭代至 P1.1。",
    )
    add_table(
        doc,
        ["对比维度", "实测表现与发现", "对后续工程的直接约束"],
        [
            [
                "Prompt 收紧（P1 → P1.1）",
                "`unknown_reason` 自相矛盾（原 5 处）和 `value=null` 却标 `photo_visible` 清零；朝向禁忌误标修正为 `model_inferred`；但马克杯形状误判与重心来源误标仍存在",
                "改提示词能消掉格式与标注错误，消不掉视觉事实判断错误，后者要靠多角度照片或换模型",
            ],
            [
                "两模型镜像失败模式",
                "`qwen3-vl-plus` 过度自信（把推断标成照片可见，甚至把逆光衍射编造成“蒸汽呈彩虹色干涉条纹表明有油膜”）；ChatGPT 过度保守（8 字段中 4 项给“无法判断”）",
                "两类模型都不能直接盲信；判错表必须分别统计“编造次数”和“不合理 unknown 次数”",
            ],
            [
                "跨 Prompt 稳定性",
                "同一张图、同一个模型，P1 下判为“长方体”，P1.1 下翻转为“圆柱”",
                "单次调用不能当定论，每件物品必须连跑 3 次检查一致性",
            ],
            [
                "分离部件与物理常识",
                "模型准确认出拆开叠在碗底的红色硅胶盖，未误答向上开盖；真正弱项在重心、稳定姿态等物理常识字段",
                "多模态擅长细部视觉观察，物理约束需结合简单规则兜底",
            ],
        ],
        col_widths_cm=[3.2, 7.6, 6.4],
        font_size=8.3,
    )
    add_body(
        doc,
        "目前 C 方向所有可执行材料已整理为标准移交包 `02_C方向移交/`（包含 `run_vlm.py`、`check_output.py`、6 版 Prompt、`vlm_schema.json`、72 行判错表 + 24 行人工真值表 `score_sheet.xlsx` 及 8 组原始输出与实验日志），接手人拿到即可直接复跑并衔接真实柜格原图与 4090 D 本地开源 VLM 测试。",
    )

    # 2.5 方向 D
    add_h2(doc, "5. 方向 D（尺度标定物）：完成水密 STL、打印作业单与独立误差口径")
    add_body(
        doc,
        "方向 D 现已全面完成设计、建模、打印规范与误差计算方法闭环。经对比 A4 纸/钢尺、印刷 ArUco/ChArUco 板、三臂 3D 标定物与台阶块四种形态，最终定稿**三臂不等长直角标定物**（X=120 / Y=90 / Z=60 mm，截面 10×10 mm，六处端面中心刻 0.6 mm 深十字，对应 30–40 cm 常规柜格尺寸）。选择不等长三臂的核心依据在于彻底消除正方体的对称朝向歧义，同时补齐平面 ArUco 无法检验 Z 轴高度拉伸/压缩的盲区。",
    )
    add_body(
        doc,
        "STL 模型通过 `trimesh + manifold3d` 真实布尔并集与差集生成（避免了多方块重叠导致切片出现内部夹层的问题），已通过水密校验（包围盒 `120×90×70 mm`，体积 `25,968 mm³`，332 个三角面，`watertight=true`，平放免支撑 + 5 mm brim）。打印作业单约定先打 1 件哑光 PLA（0.2 mm 层高、3 圈墙、20% 填充），放凉后用游标卡尺三臂各测 3 次取均值，偏差 ≤0.3 mm 合格后再打另外 2 件，实拍 `scene_v2` 时在柜格前部与后部各放 1 件并与 A4 纸/钢尺同框对照。",
    )
    add_figure(doc, FIGS_DIR / "dec02_d_image1.png", "图 9：方向 D 三臂不等长直角标定物尺寸图与端点定义（X0–X1=120 / Y0–Y1=90 / Z0–Z1=60 mm）", 6.1)
    add_figure(doc, FIGS_DIR / "dec02_d_image2.png", "图 10：方向 D 水密 STL 三视图预览（120×90×70 mm，332 三角面，免支撑打印取向）", 5.8)

    add_body(
        doc,
        "本周方向 D 重点完善了独立误差验算口径与报告模板：明确把**标定边（三臂）**与**独立验算边（柜格内宽/内深/净高及 3 件物品长宽高）**严格分开；分别计算三轴尺度系数 `s_X / s_Y / s_Z`，若三轴差异超过 2%–3% 则向 A 反馈点云存在轴向拉伸或压扁，不强行用三套尺度凑数；同时输出平均绝对误差、最大绝对误差、RMSE、平均相对误差与 2% 阈值合格率，并与 A4/钢尺 2D 基线同组对比。鉴于截至周报汇总时真实点云文件、打印回件与卡尺实测尚未到位，本方向坚持科研规范未填报任何虚构误差，按兜底要求交付了全部实测模板、口径文档与缺口清单，一旦数据到齐可在 1 小时内跑出完整误差表。",
    )

    # 三、目前存在的问题与应对措施
    add_h1(doc, "三、当前遇到的主要问题与应对措施")
    add_table(
        doc,
        ["序号", "当前主要问题", "影响范围", "应对措施与解决节点"],
        [
            [
                "1",
                "**全组缺少统一的无压缩真实柜格原图**（A 实测的 `scene_v2` 仅 `210×280` 微信压缩无 EXIF 且为空柜，B/C/D/几何都在等带物品的真实原图）",
                "卡住 A 精度评估、B 真实场景 IoU 与同号、C 真图属性、D 尺度复核和几何真实点云验证",
                "12 月 14 日由统筹组织按规范拍摄一套高分辨率原图（保留 EXIF、1× 主摄、上下留 15% 空白防 VGGT 裁边、摆 3 件典型物品 + A4/钢尺基线），原图不经压缩同步发全组，卷尺真值单独封存",
            ],
            [
                "2",
                "**C 方向（多模态物理属性）出现接手空缺**（原负责同学已转岗点云转 CAD 并交出移交包）",
                "B 依赖 C 提供类别先验词表，下游规划依赖开盖方向与禁倒置属性，且本地开源 VLM 尚未在 4090 D 上跑通",
                "下一次组会当场指定接手人（可由统筹统筹协调或拆分为词表对接与脚本批跑），直接复用 `02_C方向移交/` 资产，补跑 4090 D 本地开源 Qwen3-VL 并统一共用 API Key",
            ],
            [
                "3",
                "**方向 D 3D 打印件与游标卡尺停留在待执行**，且端面 0.6 mm 凹刻十字在哑光白/灰件上拍照对比度偏低",
                "无法开展真实 3D 三轴毫米标定与 `scene_v2` 独立验算",
                "12 月 14 日落实送打（若校内创客空间 24 小时内排不上则直接网上下单打印 3 件哑光 PLA），同步借调游标卡尺；回件后用极细黑油性笔描黑端面十字槽增强照片辨识度",
            ],
            [
                "4",
                "**跨模块数据尚未打通，存在三处接口不一致**：① A 的点云/逐图点图/`crop` 缩放参数未交付 B 与 D；② B 字段 `open_side_clear` 与 C 字段 `movable_or_open_direction` 易混淆；③ D 与几何均写了三轴标定且点云单位未显式声明",
                "各模块各自跑通但无法串联输出完整柜格 JSON",
                "下周组会通过《全组端到端联调接口规范》：A 补齐原图到点云的统一反查脚本并显式标注单位；B/C 两个字段按含义并列保留（外部无遮挡方向 vs 自身开盖方向）；统一由 D 产出 `scale_calibration.json` 供几何模块读取",
            ],
            [
                "5",
                "**VGGT 侧视存在多层帘幕状伪面，且纯几何无法补全单侧遮挡背面**（圆柱单视角深度少 61.8%）",
                "伪面会干扰 L2.5 层板平面拟合，缺背面会导致规划体积严重偏小",
                "A 在 4090 D 真图重跑时加入置信度过滤并加测 `DA3-LARGE-1.1 (use_ray_pose=True)` 对比谁伪面更少；拍照强制包含左右斜角与略俯仰角，并利用 C 判出的形状对称性配合 L2 遮挡告警处理背面",
            ],
            [
                "6",
                "**“点云 → 三维 CAD”最终做到哪一层级尚待全组拍板**",
                "影响几何方向下周投入重点",
                "下周组会正式确定范围为 **L2（物品 OBB + 平面精修）+ L2.5（柜体参数化）**，明确不做研究级 L4 特征树，确保所有产出直接服务后续装箱规划器",
            ],
        ],
        col_widths_cm=[1.0, 5.2, 4.4, 6.6],
        font_size=8.1,
    )

    # 四、下周工作计划
    add_h1(doc, "四、下周工作计划（2026 年 12 月 14 日 — 12 月 20 日）")
    add_body(
        doc,
        "下周核心目标是从“各模块在合成/公开数据上独立跑通”切入“**同一批真实无压缩柜格原图上的端到端最小闭环联调**”，在 12 月 16 日（周三）组会完成关键拍板与首批真图对齐，在 12 月 20 日前产出包含真实毫米误差表与柜格结构化 JSON 的阶段集成报告。",
    )

    add_table(
        doc,
        ["负责线", "下周具体任务与交付物", "完成时间与验收标准"],
        [
            [
                "统筹",
                "1. 组织按规范拍摄并下发无压缩真实原图 `scene_real_v1`（35–50 cm 柜格 + 3 件典型物品 + A4/钢尺基线），封存卷尺真值；\n2. 召开组会拍板 C 方向接手人、L2+L2.5 范围、判错口径与统一数据目录；\n3. 协调 4090 D 错峰时段与多模型 API Key，督办 3D 打印下单与卡尺借调。",
                "12/14 发原图并送打；12/16 组会确认全组接口；12/20 汇总阶段集成报告",
            ],
            [
                "方向 A（点云重建）",
                "1. 用无压缩原图在 4090 D 上同批跑通 VGGT-1B、DA3-LARGE-1.1（默认与 `use_ray_pose=True`）及 MapAnything，并重跑 COLMAP 确认原图分辨率下的真实差距；\n2. 封装“原图像素/掩码 ↔ 3D 点云”统一反查接口，导出 `cloud.ply`、`cameras.json`、逐图点图及 `crop/scale` 参数交付 B、D 与几何方向。",
                "12/16 前交真图多模型对比表与点云数据包，正式定出主用重建模型",
            ],
            [
                "方向 B（物品分割）",
                "1. 在 BOP-HOPE 多帧序列及真实 `scene_real_v1` 上对比“SAM 2 视频追踪”与“二维掩码投射 A 点云”两条跨视角同号路线；\n2. 补齐 `scene_real_v1` 3 件物品 × 2–3 视角的人工标准轮廓；\n3. 对比 2–3 组精简词表并输出原图尺寸单通道实例掩码 PNG 给几何方向。",
                "12/16 前出词表与同号初测；12/19 前交 `scene_real_v1` 跨视角同号掩码包",
            ],
            [
                "几何转换（点云 → CAD）",
                "1. 开展 **L2.5 柜体参数化**：从真实柜格点云通过平面拟合提取内宽、内深、层板高度与入口净空，输出规划器可读的 `cabinet_l25_param.json`；\n2. 接入 B 的真实掩码与 D 的标定系数，在真实 3 件物品点云上跑通 `l2_obb.py`，输出“上游重建误差 + 拟合误差”总误差传导表；\n3. 配合 B 用真实 BOP 物体模型补跑 18 组真实形体基准。",
                "12/18 前产出真实柜格 L2.5 + L2 结构化 JSON 及叠加核对 `.ply`/`.stl` 文件",
            ],
            [
                "方向 D（尺度标定）",
                "1. 完成三臂标定物 3D 打印回件、描黑端面十字与游标卡尺 3×3 复测（填报复测表并验 ≤0.3 mm 偏差）；\n2. 组织原柜补拍含双标定物 + A4 同框的 `scene_real_v2`；\n3. 拿到 A 的点云和端点坐标后，30–60 分钟内算出三轴比例尺 `s_X/s_Y/s_Z`、独立验算边毫米误差表及与 A4 基线对比结论。",
                "12/17 前完成打印复测与 `scene_real_v2` 拍摄；12/20 前交正式毫米级误差报告",
            ],
            [
                "方向 C（接手人）",
                "1. 接管 `02_C方向移交/` 全部脚本与判错表，按组会定好的“不合理 unknown”口径开展评测；\n2. 排期上 4090 D 跑通至少 1 个本地开源视觉大模型（如 Qwen3-VL 开源权重），记录真实显存与速度；\n3. 在真实 `scene_real_v1` 的 3 件物品上完成 3 模型 × 8 字段 × 3 次重复调用的完整判错与稳定性统计，并向 B 输出类别词表。",
                "12/16 确认接手并跑通本地开源模型；12/20 前交 72 格真图判错表与主用模型推荐",
            ],
        ],
        col_widths_cm=[2.6, 10.0, 4.6],
        font_size=8.2,
    )

    OUT_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUT_DOCX)

    chk = Document(OUT_DOCX)
    bad = []
    for i, p in enumerate(chk.paragraphs, 1):
        cleaned = p.text.replace("logs/*.csv", "")
        if "*" in cleaned or "`" in cleaned or cleaned.startswith("#"):
            bad.append((f"p{i}", p.text[:90]))
    for ti, t in enumerate(chk.tables, 1):
        for r in t.rows:
            for c in r.cells:
                cleaned = c.text.replace("logs/*.csv", "")
                if "*" in cleaned or "`" in cleaned:
                    bad.append((f"t{ti}", c.text[:90]))
    print(f"Saved: {OUT_DOCX} ({OUT_DOCX.stat().st_size} bytes)")
    print(f"Paragraphs={len(chk.paragraphs)}, Tables={len(chk.tables)}, Images={len(chk.inline_shapes)}, Unparsed={len(bad)}")
    for b in bad:
        print("  UNPARSED:", b)


if __name__ == "__main__":
    main()

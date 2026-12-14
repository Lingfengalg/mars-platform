"""
构建详尽版《MARS 组会与全组端到端联调推进方案》Word 文档（平实、直接可执行、含技术接口规范与投屏参考图）：
deliverables/MARS组会与全组端到端联调推进方案（2026-12-13）.docx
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
FIGS_DIR = RESEARCH_ROOT / "verification" / "report_figs_20261213"
OUT_DOCX = RESEARCH_ROOT / "deliverables" / "MARS组会与全组端到端联调推进方案（2026-12-13）.docx"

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


def add_rich(p, text: str, size=9.8, color=DARK, bold=False):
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
                    set_run_font(r, "Consolas", "微软雅黑", max(8.3, size - 0.5), True, color)
                else:
                    r = p.add_run(sub)
                    set_run_font(r, size_pt=size, bold=True, color=color)
        elif part.startswith("`") and part.endswith("`"):
            r = p.add_run(part[1:-1])
            set_run_font(r, "Consolas", "微软雅黑", max(8.3, size - 0.5), bold, SLATE if not bold else color)
        else:
            r = p.add_run(part)
            set_run_font(r, size_pt=size, bold=bold, color=color)


def shade_cell(cell, hex_color: str):
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>')
    cell._tc.get_or_add_tcPr().append(shd)


def set_cell_margins(cell, top=70, bottom=70, left=95, right=95):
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
    set_run_font(p.add_run(text), size_pt=10.1, bold=True, color=DARK)


def add_body(doc, text: str, size=9.7):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(1.5)
    p.paragraph_format.space_after = Pt(4.5)
    p.paragraph_format.line_spacing = 1.4
    add_rich(p, text, size=size)


def add_bullet(doc, text: str, size=9.5):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(1.2)
    p.paragraph_format.space_after = Pt(2.6)
    p.paragraph_format.line_spacing = 1.38
    p.paragraph_format.left_indent = Cm(0.65)
    p.paragraph_format.first_line_indent = Cm(-0.35)
    set_run_font(p.add_run("• "), size_pt=size, bold=True, color=SLATE)
    add_rich(p, text, size=size)


def add_code_block(doc, title: str, lines: list[str]):
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    shade_cell(cell, "F3F4F6")
    set_cell_margins(cell, top=80, bottom=80, left=130, right=120)
    cell._tc.get_or_add_tcPr().append(
        parse_xml(
            f'<w:tcBorders {nsdecls("w")}>'
            f'<w:top w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
            f'<w:bottom w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
            f'<w:right w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
            f'<w:left w:val="single" w:sz="16" w:space="0" w:color="2B547E"/>'
            f'</w:tcBorders>'
        )
    )
    p0 = cell.paragraphs[0]
    p0.paragraph_format.space_before = Pt(0)
    p0.paragraph_format.space_after = Pt(3)
    set_run_font(p0.add_run(title), size_pt=9.2, bold=True, color=NAVY)
    for idx, ln in enumerate(lines):
        p = cell.add_paragraph()
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(1 if idx < len(lines) - 1 else 0)
        p.paragraph_format.line_spacing = 1.18
        set_run_font(p.add_run(ln), font_name="Consolas", east_asia="微软雅黑", size_pt=8.4, color=DARK)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(4)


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
        add_rich(p, ln, size=9.3, color=DARK)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(3)


def add_table(doc, headers: list[str], rows: list[list[str]], col_widths_cm: list[float] | None = None, font_size=8.3):
    tbl = doc.add_table(rows=len(rows) + 1, cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.style = "Table Grid"
    for c_idx, h in enumerate(headers):
        cell = tbl.rows[0].cells[c_idx]
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        shade_cell(cell, "1B365D")
        set_cell_margins(cell, top=60, bottom=60, left=70, right=70)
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
            set_cell_margins(cell, top=58, bottom=58, left=70, right=70)
            if col_widths_cm:
                cell.width = Cm(col_widths_cm[c_idx])
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(1)
            p.paragraph_format.line_spacing = 1.22
            add_rich(p, val, size=font_size, color=DARK)

    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(4)


def add_figure(doc, img_path: Path, caption: str, width_inches: float = 6.1):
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
    set_run_font(p_cap.add_run(caption), size_pt=8.7, color=MUTED, italic=True)


def add_page_footer(doc):
    for section in doc.sections:
        footer = section.footer
        p = footer.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        set_run_font(p.add_run("MARS 组会与全组端到端联调推进方案（2026-12-13 编制）"), size_pt=8.2, color=MUTED)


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
        "MARS 组会与全组端到端联调推进方案",
        "编制日期：2026 年 12 月 13 日  |  适用对象：负责人主持开会 + 全组联调对照执行",
        "核心目标：拍板 6 项悬决事项，用同一套无压缩真实柜格原图打通 A → B → D → 几何(L2/L2.5) → C 的最小闭环",
    )

    # 一、会议议程与 6 项必须当场拍板的决议
    add_h1(doc, "一、下一次组会安排与 6 项必须拍板的决议（总时长约 45 分钟）")
    add_body(
        doc,
        "经过前两周的单点推进，A（VGGT/COLMAP）、B（GroundingDINO+SAM 2）、几何转换（L2 OBB 与平面精修）、C（Prompt P1.1 与移交包）以及 D（水密三臂 STL 与误差口径）在各自测试集上都已经跑通。这次组会不再长篇回顾单点过程，全部精力用来**解决跨组断层、拍板 6 项决议、把每个人对齐到同一套真实数据与接口上**。",
    )

    add_table(
        doc,
        ["环节", "时间", "主导/发言", "核心议题", "散会产出"],
        [
            ["1. 开场对齐现状", "5 分钟", "统筹", "一句话过完四条线当前成绩，点出目前“各自跑通但没串起来”的现实", "全组进入联调视角"],
            ["2. 拍板 6 项决议", "15 分钟", "全组逐项确认", "① CAD 范围定 L2+L2.5；② C 方向谁接手；③ 重拍真原图；④ D 送打与卡尺；⑤ B/C 字段与判错口径；⑥ D 与几何三轴标定分工", "6 项决议逐条签字落人落时间"],
            ["3. 对齐目录与接口", "12 分钟", "统筹 + A/B/D/几何", "过一遍第 2、3 节的共享目录树、坐标与单位标注、A 反查函数、B/C 字段边界和 L2.5 输出结构", "所有人拿到一致的文件名与 JSON 规范"],
            ["4. 确认双步实拍细节", "8 分钟", "统筹 + D + A", "敲定 12/14 拍 `scene_real_v1` 和回件后拍 `scene_real_v2` 的柜子、3 件物品、拍摄人和真值封存人", "实拍时间、地点、物品单落定"],
            ["5. 过 7 天倒排计划", "5 分钟", "全组复述", "每人复述 12/16 检查点和 12/20 交付物，确认 4090 D 错峰时段", "散会即开始按表执行"],
        ],
        col_widths_cm=[2.6, 1.5, 2.3, 6.6, 4.2],
        font_size=8.2,
    )

    add_box(
        doc,
        "主持人开场参考（1 分钟切入正题）",
        [
            "“大家这周单点都做得很扎实：A 在真木柜上测出了 VGGT 覆盖率 94.7% 对比 COLMAP 20.5%，B 在 HOPE 上定出了 GroundingDINO+SAM 2 把精度拉到 75.4%，几何方向把 L2 方块拟合误差压到了 0.2 毫米，D 把 STL 和误差模板全做齐了，C 移交包也很完整。”",
            "“但咱们现在有一个共同的硬伤：每个人手里跑的数据都不是同一批，A 跑的是 210×280 压缩空柜图，B/C/D/几何全在等真正带物品的手机原图，而且 C 方向转岗后需要有人接棒。今天这 45 分钟，咱们先把 6 件事拍板定死，明天就开始用同一套无压缩真图把整条链路串起来。”",
        ],
        bg="EEF4FB",
        border="2B547E",
    )

    add_h2(doc, "必须当场拍板的 6 项决议清单（开会逐项勾选）")
    add_table(
        doc,
        ["序号", "待拍板事项", "推荐直接采用的方案与理由", "现场确认记录"],
        [
            [
                "决议 1",
                "「点云 → 三维 CAD」做到哪一层？",
                "**定死 L2（物品 OBB + 平面精修）+ L2.5（柜体参数化：内宽/内深/层板高度/开口净空）**，L3 有余力再看，**明确不做 L4 参数化特征树**。理由：收纳规划器（CP-SAT）和固定 Three.js 模板只需要准确包围盒与柜体净空参数，L4 属研究级且规划器用不到。",
                "☐ 通过  负责人：____",
            ],
            [
                "决议 2",
                "C 方向（多模态属性）由谁接手？",
                "二选一当场落名：**方案甲（推荐）**：由统筹或当前课业/工作量最轻的一位成员整体接管 `02_C方向移交/`，直接复用现成脚本补跑 4090 D 本地开源 Qwen3-VL 和真图 72 格判错；**方案乙**：拆成两小块——B 负责维护 6–8 类分割词表，统筹指定一人专门跑 `run_vlm.py` 产出 8 字段属性与判错表。",
                "☐ 方案甲 / ☐ 方案乙\n接手人：____",
            ],
            [
                "决议 3",
                "废止 `210×280` 微信图，统一实拍无压缩原图",
                "采用**双步不干等实拍**：**12 月 14 日**先拍 `scene_real_v1`（35–50 cm 柜格 + 3 件典型物品 + A4/钢尺基线，原图保留 EXIF）解除 A/B/C/几何阻塞；打印件一到原地原物补拍含双标定物的 `scene_real_v2` 完成 D 的 3D 闭环。",
                "☐ 通过\n拍摄人：____\n真值保管：____",
            ],
            [
                "决议 4",
                "D 方向 3D 打印与游标卡尺立刻落地",
                "明天（12/14）上午确认校内创客空间能否 24 小时内上机；**排不上就直接网上下单打印 3 件哑光灰/白 PLA**（按 `角色D_三臂标定物_120-90-60.stl`，0.2 mm 层高、3 墙、20% 填充、免支撑、5 mm brim，费用组内分摊），同步定死游标卡尺借调人，回件后用极细黑油性笔描黑 0.6 mm 端面十字。",
                "☐ 校内 / ☐ 网单\n下单人：____\n卡尺借调：____",
            ],
            [
                "决议 5",
                "B 与 C 字段边界 + “不合理 unknown”判错口径",
                "**字段解耦**：B 输出的 `open_side_clear` 定义为“物品外部哪几侧无遮挡可取放”，C 输出的 `movable_or_open_direction` 定义为“物品自身盖子/抽屉往哪开”，含义不同、并列保留不冲突。**判错口径**：直接采用本文第 3.6 节的 4 条统一规则。",
                "☐ B/C 双方确认\n☐ 判错口径通过",
            ],
            [
                "决议 6",
                "D 与几何方向的三轴标定职责合并",
                "明确由 **D 统一负责物理标定计算与独立验算误差报告**，产出标准文件 `scale_calibration.json` 与毫米级点云 `cloud_mm.ply`；几何方向的 `l2_obb.py` 与 L2.5 直接读取 `cloud_mm.ply`，不再独立猜单位或重复标定。",
                "☐ D/几何双方确认",
            ],
        ],
        col_widths_cm=[1.4, 3.2, 9.2, 3.4],
        font_size=8.1,
    )

    # 二、全组端到端数据流与统一共享目录树
    add_h1(doc, "二、全组端到端数据流与统一共享目录树")
    add_body(
        doc,
        "此前出现“A 跑 `210×280` 空柜图、D 拿不到点云、B 和几何各自找公开数据集”的根源，是没有一个全员共同读写的固定目录结构。从 `scene_real_v1` 起，全组在网盘 / 校内 4090 D 持久化目录 `/home/uSTUDENT_ID/mars_shared/` 严格采用以下统一目录树，任何版本更新只新增目录或带后缀文件，**不覆盖原始照片和原点云**。",
    )

    add_code_block(
        doc,
        "统一共享目录结构（scene_real_v1 / scene_real_v2 同构）",
        [
            "mars_shared/",
            "├── scene_real_v1/                          # 12/14 拍摄：含 3 件物品 + A4/钢尺基线（无压缩原图）",
            "│   ├── 00_raw_images/",
            "│   │   ├── clean/                          # img_01.jpg .. img_08.jpg（完整无遮挡 6–8 张，保留 EXIF）",
            "│   │   ├── occluded/                       # occ_01.jpg .. occ_04.jpg（可选，偏角/局部遮挡验证用）",
            "│   │   ├── scene_meta.json                 # 拍摄机型、1×焦距、柜格概览、item_01..03 文本标签与 A4 摆放说明",
            "│   │   └── a4_baseline_measured.json       # 公开已知：A4/钢尺实测边长（297.0 mm / 210.0 mm）",
            "│   ├── 01_role_a_recon/                    # 方向 A 写入（先放 vggt_1b 与 da3_large 两套子目录）",
            "│   │   ├── vggt_1b/",
            "│   │   │   ├── cloud_relative.ply          # 相对尺度世界点云（显式声明单位：relative）",
            "│   │   │   ├── cameras.json                # K、T_c2w、orig_wh、model_wh、crop_box、scale_xy",
            "│   │   │   ├── pointmaps/                  # view_01.npy (H_m,W_m,3) + conf_01.npy (H_m,W_m)",
            "│   │   │   └── recon_meta.json             # 模型名、显存、耗时、过滤阈值、crop 损失说明",
            "│   │   └── da3_large_raypose/              # 同结构，供真图对比定型",
            "│   ├── 02_role_b_seg/                      # 方向 B 写入",
            "│   │   ├── masks_auto/                     # view_01_ids.png ..（原图尺寸单通道 uint8，0=背景，1/2/3=item_01..03）",
            "│   │   ├── masks_gt_manual/                # 2–3 视角人工标准轮廓（与 auto 同尺寸同编号）",
            "│   │   ├── seg_manifest.json               # 词表、阈值、跨视角同号方法、open_side_clear、遮挡等级",
            "│   │   └── item_pointclouds/               # 结合 A 逐图点图切出的 item_01_rel.ply .. item_03_rel.ply",
            "│   ├── 03_role_d_calib/                    # 方向 D 写入（v1 仅出 A4 2D 基线；v2 出完整 3D 三轴标定）",
            "│   │   ├── marker_endpoints_3d.csv         # A/D 共同确认的端点像素与三维坐标",
            "│   │   ├── scale_calibration.json          # s_X、s_Y、s_Z、主 s、三轴差异百分比、是否触发 >2% 告警",
            "│   │   ├── cloud_mm.ply                    # 换算为毫米后的整场景点云（显式 units=mm）",
            "│   │   └── error_report.xlsx               # 揭盲后填写的独立验算边误差表（与 A4 基线对照）",
            "│   ├── 04_geom_l2_cad/                     # 几何转换方向写入",
            "│   │   ├── items_l2_obb.json               # item_01..03 的长宽高、中心、朝向、支撑面、遮挡告警",
            "│   │   ├── cabinet_l25_param.json          # L2.5 柜体参数化：内宽/内深/净高、层板高度、入口净空",
            "│   │   └── visuals/                        # item_XX_box.stl / .ply 与 cabinet_l25.ply（叠图验收）",
            "│   └── 05_role_c_vlm/                      # C 方向接手人写入",
            "│       ├── item_01..03_vlm_3runs.json      # 3 模型 × 3 次重复调用的 8 字段标准输出",
            "│       ├── category_prompt_list.json       # 提供给 B（GroundingDINO）的 5–10 类精简词表",
            "│       └── score_sheet_real_v1.xlsx        # 真图 72 格判错表（单列编造次数与不合理 unknown 次数）",
            "├── scene_real_v2/                          # 打印件回件后原柜原物补拍（含前左 marker_01 + 后右 marker_02 + A4）",
            "└── 99_sealed_gt_coordinator_only/        # 仅统筹本地保存，揭盲前绝不上传共享文件夹！",
            "    └── measured_gt_v1_v2.csv               # 柜格内宽/内深/净高 + item_01..03 卷尺/卡尺实测真值（mm）",
        ],
    )

    add_h2(doc, "全链路数据交接总表")
    add_table(
        doc,
        ["链路环节", "上游交付物", "强制格式与单位", "下游消费方", "交接自检方法"],
        [
            ["统筹 → 全组", "`00_raw_images/`", "原图 JPG/PNG（≥1920px，含 EXIF），统一 `cabinet_01` / `item_01..03`", "A / B / C / D", "核对分辨率、EXIF 焦距与画面留白 ≥15%"],
            ["A → B / D / 几何", "`cloud_relative.ply` + `cameras.json` + `pointmaps/`", "世界系相对单位（显式写 `units=relative`），附 `crop_box` 与反查脚本", "B / D / 几何", "用反查脚本点 2 个柜角，两图重投影三维偏差 <1%"],
            ["C → B", "`category_prompt_list.json`", "5–10 个高频英文/双语类名，不含真值数量与尺寸", "B（GroundingDINO）", "无泄题检查，直接喂入 DINO 验证无语法报错"],
            ["B → 几何", "`masks_auto/` + `seg_manifest.json`", "原图尺寸单通道 uint8 PNG（像素值 `1/2/3` 对应 `item_01..03`）", "几何（L2）", "掩码尺寸与原图宽高完全一致，ID 跨视角不串号"],
            ["D → 几何 / 规划", "`scale_calibration.json` + `cloud_mm.ply`", "严格毫米（`units=mm`），标定边与验算边分离，附三轴差异", "几何 / A / 统筹", "三轴差异 >2% 自动报警；验证 `cloud_mm.ply` 对角线量级在数百 mm"],
            ["几何 + C → 规划器", "`cabinet_l25_param.json` + `items_l2_obb.json` + `item_XX_vlm.json`", "统一 `item_id` 主键，毫米尺寸 + 定性物理属性 + 遮挡/未知告警", "下阶段 CP-SAT / Three.js", "将 `.ply` 盒框叠加原点云可视化检查无明显偏斜和穿模"],
        ],
        col_widths_cm=[2.4, 3.4, 4.8, 2.2, 4.4],
        font_size=8.0,
    )

    # 三、六大跨模块技术接口硬规范
    add_h1(doc, "三、六大跨模块技术接口硬规范（直接照此对齐代码）")

    add_h2(doc, "3.1 接口 1：A 方向导出规范与“原图像素 ↔ 3D 点云”精确反查")
    add_body(
        doc,
        "A 方向本周实测暴露出两个会直接卡死下游 B 和 D 的技术细节：一是 VGGT 的 `crop` 模式会裁掉竖图上下各 12.5% 再缩至 `518×518`，如果不输出精确的缩放与裁剪框，B 的原图掩码和 D 的端面十字坐标就会全部错位；二是 VGGT 左视图存在**多层帘幕状伪面**，如果不滤掉低置信度飞点，几何方向的 L2.5 层板平面拟合容易把伪面当成隔板。",
    )
    add_bullet(doc, "**强制输出 `cameras.json` 裁剪映射字段**：每帧必须包含 `orig_wh: [W0, H0]`、`model_wh: [Wm, Hm]`、`crop_xyxy_in_orig: [x1, y1, x2, y2]`（在原图坐标系下实际保留的区域），并由 A 提供统一反查脚本 `pixel_to_3d(view_id, u_orig, v_orig)`——换算公式为 `u_m = (u_orig - x1) / (x2 - x1) * Wm`，`v_m = (v_orig - y1) / (y2 - y1) * Hm`，落出 `[0, Wm)×[0, Hm)` 直接返回 `out_of_crop=True`。")
    add_bullet(doc, "**显式单位声明防误判**：几何同学目前用“点云对角线 `<10` 视为米”的启发式判断有误判风险。从本次联调起，A 在 `recon_meta.json` 中显式写入 `units: \"relative\"`，经 D 乘完比例尺保存 `cloud_mm.ply` 时显式写入 `units: \"mm\"`，彻底取消猜单位逻辑。")
    add_bullet(doc, "**针对 VGGT 侧视伪面的真图对比动作**：在 4090 D 跑 `scene_real_v1` 时，A 同步跑两项对比：① VGGT-1B 按置信度分位（如丢弃最低 20%–35% 置信度点 + 统计离群滤波）前后侧视图对比；② 同批原图跑 **`DA3-LARGE-1.1`（默认 + `use_ray_pose=True`）** 与 **MapAnything**，直接对比谁在真实柜格侧视伪面最少、点云最干净，据此拍板主模型。")

    add_h2(doc, "3.2 接口 2：B 方向分割规范与 B/C 字段彻底解耦")
    add_bullet(doc, "**主用配置固定**：采用 GroundingDINO + SAM 2；词表控制在 5–10 类（初始默认 `box. bottle. can. bag. package. cup. bowl.`，由 C 根据首图粗看微调），**严禁把真值物品数量或精确尺寸写入提示词**；`box_threshold` 从 `0.25` 起调，每次只动一个参数。")
    add_bullet(doc, "**输出掩码严格同尺寸同编号**：保存为原图尺寸单通道 `uint8` PNG（例如原图 `4000×3000`，掩码必须也是 `4000×3000`），像素值 `0` 为背景，`1, 2, 3` 严格对应 `item_01, item_02, item_03`，不得随意重排。")
    add_bullet(doc, "**跨视角同号验证两条路线对比**：在 `scene_real_v1` 上同时测 ① SAM 2 视频追踪（将多角度照片按从左到右连续排成伪视频流）和 ② 将各视角掩码通过 A 的 `pointmaps` 投到 3D 点云做空间 IoU 聚类，统计跨图 ID 保持率与串号次数。")
    add_bullet(doc, "**解决 B 与 C 的字段名冲突（核心约定）**：此前 C 指出 B 用 `open_side_clear` 而 C 用 `movable_or_open_direction`。经核对两者物理含义本就不同，**并列保留、职责分离**：")
    add_table(
        doc,
        ["字段名", "负责方", "精确物理含义", "允许取值示例"],
        [
            ["`open_side_clear`", "方向 B（或结合 3D 点云）", "物品**外部周边**哪几侧目前没有被别的物品或柜壁挡住（空间取放通畅性）", "`[\"front\", \"top\"]` / `[\"front\"]` / `[\"unknown\"]`"],
            ["`movable_or_open_direction`", "方向 C（多模态属性）", "物品**自身结构**的盖子、门或抽屉需要往哪边打开（物理交互方向）", "`\"向上开盖\"` / `\"向前抽拉\"` / `\"无需开合\"` / `null`"],
        ],
        col_widths_cm=[3.6, 2.8, 6.2, 4.6],
        font_size=8.2,
    )

    add_h2(doc, "3.3 接口 3：D 方向三轴尺度标定输出与独立验算规范")
    add_bullet(doc, "**统一标定系数文件 `scale_calibration.json`**：打印件卡尺复测后（每臂测 3 次取均值，偏差 ≤0.3 mm），D 结合 A 给出的 `X0/X1`、`Y0/Y1`、`Z0/Z1` 三维坐标计算 `s_X, s_Y, s_Z` 与综合系数 `s`，写入 `scale_calibration.json`（含 `anisotropy_pct` 三轴极差百分比与 `anisotropy_alert: bool`）。若三轴差异 `>2%–3%`，必须立刻标红反馈给 A 查点云形变，不强行用三套尺度掩盖重建畸变。")
    add_bullet(doc, "**严格标定边与验算边分离**：三臂（120/90/60 mm）仅用于求 `s`，绝不计入误差成绩；统筹揭盲后，仅用独立实测边（`cabinet_01` 内宽/内深/净高 + `item_01..03` 长宽高共 12 条边）计算绝对误差、相对误差、RMSE 与 2% 合格率，并与同场景 A4 纸 `297 mm` 2D 基线同表对比。")
    add_bullet(doc, "**实操防踩坑提醒**：D 的三臂截面是 `10×10 mm`，端面十字槽深 `0.6 mm`。打印回件后务必用**极细黑色油性记号笔描黑十字槽**；拍摄时优先选 35–50 cm 宽的单格柜子，确保端面在模型点图里占足够像素，避免边缘深度飞点污染。")

    add_h2(doc, "3.4 接口 4：几何转换方向（L2 物品 + L2.5 柜体参数化）统一 JSON 规范")
    add_body(
        doc,
        "几何方向本周已完成纯 numpy 的 `l2_obb.py`（输入单品 `N×3` 毫米点云，返回长宽高、中心、旋转轴、支撑面高度与背面遮挡告警）。下周正式确定只做 **L2 巩固 + L2.5 柜体参数化**，输出两份面向 CP-SAT 收纳规划器与固定 Three.js 渲染模板的标准 JSON：",
    )
    add_code_block(
        doc,
        "L2.5 柜体参数化输出约定（cabinet_l25_param.json 示例结构）",
        [
            "{",
            '  "cabinet_id": "cabinet_01",',
            '  "units": "mm",',
            '  "coord_frame": "X=向右(内宽), Y=向内(内深), Z=向上(净高), 原点=底层内腔前左底角",',
            '  "outer_planes_inlier_ratio": 0.91,',
            '  "compartments": [',
            "    {",
            '      "comp_id": "comp_01",',
            '      "inner_width_x": 420.5,      // 平面中位数拟合所得左右侧板内距',
            '      "inner_depth_y": 295.0,      // 入口前沿至背板内面距离',
            '      "clear_height_z": 310.2,     // 底板上表面至上层板下表面净高',
            '      "shelf_z_bottom": 0.0,',
            '      "shelf_z_top": 310.2,',
            '      "front_opening_rect_mm": [420.5, 310.2],',
            '      "back_wall_observed": true,',
            '      "confidence_warning": null   // 若某壁面点云缺失或受 VGGT 伪面影响，显式写告警',
            "    }",
            "  ]",
            "}",
        ],
    )
    add_bullet(doc, "**如何处理纯几何救不回来的“缺背面深度”**：基准已证明圆柱单视角深度会缩 61.8%、方块背面缺失 30% 会缩 11.6 mm。当 `l2_obb.py` 触发某轴“单侧无点”告警时，必须把该轴写入 `unreliable_axes: [\"Y\"]`，下游规划器读取该标记后：① 若 C 方向判出 `shape == \"圆柱\"` 且直立，则允许按可见直径对称补齐深度并标注 `reconstructed_by_symmetry: true`；② 若为非对称方盒，则提示用户补拍侧面或保守预留安全余量，绝不把偏小的残缺深度当真实尺寸。")

    add_h2(doc, "3.5 接口 5：C 方向接手指南与“不合理 unknown”统一判错口径")
    add_body(
        doc,
        "原 C 同学的移交包 `02_C方向移交/` 非常完整，接手人无需从零写代码，按以下四步即可在半天内接上进度：",
    )
    add_bullet(doc, "**第一步（10 分钟复现）**：解压 `02_C方向移交/`，先读 `README.md` 和 `vlm_schema.json`，跑 `python offline_rehearsal.py` 和 `python check_output.py` 验证脚本和自查逻辑正常。")
    add_bullet(doc, "**第二步（申请/统一 API + 排 4090 D 跑本地开源）**：① 统筹协调组内共用 API Key，开通至少 2 个在线视觉模型（如 `qwen3-vl-plus` 与 `qwen-vl-max` 或 `GLM-4.5V`）；② 申请校内 4090 D 整卡时段（单卡 24 GB 即可，权重存 `/home/uSTUDENT_ID/.cache/huggingface` 持久不丢，通过 `hf-mirror.com` 下载开源 **Qwen3-VL-8B-Instruct** 或 **InternVL2.5-8B**），把 `run_vlm.py` 接上本地 OpenAI 兼容端口或 Transformers 推理，补齐“开源可本地部署”这一栏实测数据（记录真实显存与单次耗时）。")
    add_bullet(doc, "**第三步（真图 3 次重复跑批与一致性统计）**：拿到 `scene_real_v1` 的 `item_01..03` 原图裁剪/整图后，对每个模型跑 **3 次重复调用**（采用已验证的 `prompt_P1_1_strict.txt`），检查字段是否翻转，并把统计填进 `score_sheet.xlsx`（72 格判错表：3 件物品 × 3 模型 × 8 字段）。")
    add_bullet(doc, "**第四步（全组统一“合理 unknown vs 不合理 unknown”判错口径）**：")

    add_box(
        doc,
        "组会统一判错口径：4 条直接可判的标准（解决跨人不可比问题）",
        [
            "1. **必须给明确值，给 `unknown` 计为“不合理 unknown”（过度保守）**：画面清晰拍到主体外观特征，只需一步基础生活常识即可推出——例如敞口马克杯/水碗清晰可见开口朝上时，`orientation_constraint` 必须判“必须直立”；完整带盖方盒能看到顶面盒盖缝与卡扣时，`movable_or_open_direction` 必须判“向上开盖”。",
            "2. **允许且鼓励给 `unknown`（合理诚实）**：信息在所有输入照片中均被物理遮挡或不可观测——例如不透明密闭盒子无法看到里面装满还是空盒时的 `center_of_mass_hint`（重心）、完全拍不到背面/底面开关机构时的开合方式、看不清材质脆性时的堆叠禁忌。",
            "3. **单独记为“编造（Hallucination）”的红线**：在 `evidence` 里描述了照片中根本不存在的物理现象或物体（如把逆光衍射说成“表面有油膜”、把无盖杯子说成“顶部带旋钮盖”），无论最终 `value` 碰巧对不对，一律单列计为 1 次编造。",
            "4. **来源误标单独扣分**：照片里看不见但靠常识推出来的结论（如空碗重心偏下、带盖上方禁叠），`source_type` 必须标 `model_inferred`，错标成 `photo_visible` 计为 1 次来源错误。",
        ],
        bg="FFF8E7",
        border="D97706",
        title_color=WARN_TEXT,
    )

    # 四、双步实拍执行手册
    add_h1(doc, "四、真实柜格双步实拍执行手册（彻底取代 210×280 压缩图）")
    add_body(
        doc,
        "为防止全组被 3D 打印物流拖死，采用**同柜同物双步实拍**：**第一步（12/14 周一）**先放 A4 纸和钢尺拍 `scene_real_v1`，当天解锁 A、B、C、几何四条线的真实原图联调；**第二步（打印件回件后，预计 12/16–12/17）**在同一个柜格摆回同样 3 件物品，再放入卡尺复测合格的 2 个三臂标定物与同框 A4 纸，拍 `scene_real_v2` 完成 D 的 3D 尺度闭环。",
    )

    add_h2(doc, "4.1 选柜子与选 3 件物品标准（一次覆盖所有测试难例）")
    add_table(
        doc,
        ["要素", "推荐选型", "为什么这么选"],
        [
            ["柜格（`cabinet_01`）", "宿舍书架或实验室置物架的**单个或双层格口**，单格内宽 **35–50 cm**、内深 25–35 cm、净高 28–40 cm，背景尽量干净、室内灯光均匀不逆光", "35–50 cm 宽度与 D 同学的 `120×90×60 mm` 标定物尺寸完美匹配，在 518 px 点图里标定臂占 120–180 像素，精度远好于拍 90 cm 大柜"],
            ["`item_01`（方盒类）", "1 件**带明确向上掀盖或抽拉方向的方正收纳盒/纸盒**（尺寸约 12–22 cm，有清晰棱角与少量表面文字纹理）", "同时检验 A 平面重建、B 规则分割、几何 L2 平面精修（目标误差 <2 mm）以及 C 对“向上开盖 + 上方禁叠”的判断"],
            ["`item_02`（圆柱/敞口类）", "1 件**敞口水杯、马克杯或带盖圆柱水瓶**（避免全透明纯玻璃，可选磨砂/陶瓷/带商标塑料）", "检验几何 L2 角点支撑自动跳过精修（防缩瘪）、单侧视角缺背面告警，以及 C 对“敞口必须直立”的判错口径"],
            ["`item_03`（异形/生活件）", "1 件**非规整形状或带把手/喷头的日用品**（如带把手的洗护瓶、异形充电头盒或折叠吹风机）", "检验 B 在遮挡下的掩码贴合度（IoU）、几何保守包络效果，以及 C 对异形物“稳定姿态 / 重心”的真实能力"],
            ["参照基线", "`scene_real_v1`：平整 A4 打印纸（`297×210 mm`）平铺柜底，旁边可并放一把 30 cm 钢尺；`scene_real_v2`：加放前左 `marker_01` 与后右 `marker_02`（十字槽已描黑）", "保证 `v1` 当天就能出 2D 基线换算，`v2` 同框比较 3D 标定物与 A4 纸的精度差距"],
        ],
        col_widths_cm=[2.8, 7.2, 7.2],
        font_size=8.2,
    )

    add_box(
        doc,
        "现场实拍 8 条硬核检查项（拍完当场逐项核对，不达标立刻重拍）",
        [
            "☐  1. **严禁微信普通发送**：拍摄完用数据线、AirDrop、QQ 原文件或网盘压缩包传电脑，抽查属性确认分辨率 ≥ `1920×1080` 且 **EXIF 焦距信息完整**。",
            "☐  2. **锁死 1× 主摄**：关闭自动微距、超广角自动切换、人像虚化、HDR 合成剧烈畸变与闪光灯；全程同一台手机同一档焦距拍完。",
            "☐  3. **上下留白 15%**：取景框里柜格上下边缘各留至少 15% 空间（不要顶天立地贴边拍），给 VGGT 的 12.5% 竖图裁剪留出安全余量。",
            "☐  4. **6–8 张覆盖多角度**：`clean` 组拍 6–8 张——正面中、正面左偏 25°、正面右偏 25°、略俯视（能看清层板顶面和物品顶部）、略仰视（能看清上层板底面），相邻照片重叠 >60%。",
            "☐  5. **补拍 4 张 `occluded` 组**：原地不动柜子，仅轻微调整 1 件物品形成局部前后遮挡（或只换大角度拍遮挡），另建文件夹 `occluded/`，用于测试 B 的遮挡分割和几何告警。",
            "☐  6. **标定物清晰度核对**：确保 A4 纸四角平整不翘边、`scene_real_v2` 中 2 个三臂标定物的 X/Y/Z 描黑端面十字至少在 3 张以上照片中清晰无遮挡、无强反光。",
            "☐  7. **防反光与手抖**：每拍完一张放大看端面十字和物体边缘是否清晰不糊，拍糊当场删掉重拍。",
            "☐  8. **现场量真值并严格封存**：拍完立刻用卷尺/卡尺量柜格内宽、内深、净高及 3 件物品最大外形长宽高（每项量 2 次取平均，单位 mm），填入 `measured_gt.csv` **只交统筹私存，绝不发大群**。",
        ],
        bg="FEF2F2",
        border="DC2626",
        title_color=RED_TEXT,
    )

    # 五、7 天倒排联调日程与个人行动清单
    add_h1(doc, "五、7 天倒排联调日程与各角色行动清单（12 月 14 日 — 12 月 20 日）")
    add_table(
        doc,
        ["日期", "关键里程碑", "各角色并行动作"],
        [
            [
                "12/14（周一）",
                "**解除原图阻塞 + 打印下单**",
                "统筹：上午拍完 `scene_real_v1` 无压缩原图上传共享目录、封存 `measured_gt.csv`；落实 C 方向接手人与共用 API Key。\nD：上午落实 3D 打印（校内排不上直接网上下单 3 件）并借游标卡尺。\nA：收到原图后当晚排 4090 D 跑通 VGGT-1B 与 DA3-LARGE-1.1。",
            ],
            [
                "12/15（周二）",
                "**A 点云下发 + B/C/几何开跑真图**",
                "A：导出 `cloud_relative.ply`、`cameras.json`、`pointmaps/` 及原图反查脚本发共享目录。\nB：在 `scene_real_v1` 跑 GroundingDINO + SAM 2，补 2–3 视角人工 GT，试跑两种跨视角同号。\nC 接手人：复现移交包，在 4090 D 跑通本地开源 Qwen3-VL，给 B 输出精简词表。\n几何：基于 A 真柜点云开始编写 L2.5 柜体平面参数化模块。",
            ],
            [
                "12/16（周三）",
                "**周三组会检查点（联调过半验收）**",
                "全组 30 分钟过联调进度：① 定型 A 的主用重建模型（VGGT vs DA3-Large）；② 检查 B 真图掩码投 A 点云是否对得齐；③ 看几何 L2.5 柜体参数初版和 L2 物品初测；④ 确认 D 打印回件进度与 `scene_real_v2` 拍摄时间。",
            ],
            [
                "12/17（周四）",
                "**D 回件复测 + `scene_real_v2` 补拍**",
                "D：打印件回件后描黑端面十字，用游标卡尺 3×3 复测并判定 ≤0.3 mm；与统筹、A 原柜补拍含双三臂标定物 + A4 的 `scene_real_v2`。\nA：当晚在 4090 D 用已定型主模型跑完 `scene_real_v2` 导出点云与端点三维坐标给 D。",
            ],
            [
                "12/18（周五）",
                "**D 出毫米误差 + 全链路 JSON 合龙**",
                "D：算出 `scale_calibration.json`、生成 `cloud_mm.ply`，统筹揭盲后 D 在 1 小时内填完独立验算边毫米误差表及与 A4 基线对比。\n几何：读 `cloud_mm.ply` 与 B 的真实掩码，产出最终 `cabinet_l25_param.json` + `items_l2_obb.json` + 叠图验证 `.ply`。\nC 接手人：在 `scene_real_v1` 补完 3 模型 × 3 次重复的 72 格判错表。",
            ],
            [
                "12/19–12/20（周末）",
                "**视觉三周收官整合与第 3 周周报**",
                "全组汇总真实柜格端到端样片（输入原图 → 毫米点云 → 同号掩码 → L2/L2.5 柜格与物品 JSON → C 物理属性 JSON → 真实毫米误差表），由统筹整理提交第 3 周周报，并准备切入下一阶段收纳规划器与 Three.js 展示。",
            ],
        ],
        col_widths_cm=[2.4, 3.6, 11.2],
        font_size=8.1,
    )

    add_h2(doc, "各角色自查验收清单（发群各自对号入座）")
    add_table(
        doc,
        ["角色", "下周必须拿出的硬交付（以共享目录实际落盘文件为准）"],
        [
            ["统筹", "☐ `scene_real_v1` / `v2` 无压缩原图与 `scene_meta.json`；☐ 封存的 `measured_gt.csv`；☐ 落实 C 接手人、4090 D 时段与共用 API；☐ 12/20 提交视觉攻坚收官周报。"],
            ["方向 A", "☐ 4090 D 上真图 VGGT-1B / DA3-LARGE-1.1（含 `use_ray_pose=True`）/ MapAnything / COLMAP 同批对比表；☐ 含 `crop_box` 与反查脚本的 `01_role_a_recon/` 数据包；☐ 正式定型主用重建模型。"],
            ["方向 B", "☐ BOP-HOPE 与 `scene_real_v1` 两种跨视角同号对比数据；☐ `scene_real_v1` 原图尺寸单通道同号掩码包（含 2–3 视角人工 GT）；☐ 2–3 组词表精度/召回消融结果。"],
            ["几何转换", "☐ L2.5 柜体参数化代码与真实柜格 `cabinet_l25_param.json`；☐ 接入 B 掩码与 D 毫米点云后的 `items_l2_obb.json` 与叠图 `.ply`/`.stl`；☐ “上游重建误差 + 拟合误差”传导汇总表。"],
            ["方向 D", "☐ 3 件标定物实拍照片与卡尺 3×3 复测表；☐ `scale_calibration.json` 与 `cloud_mm.ply`；☐ 揭盲后的独立验算边毫米误差表（3D 标定物 vs A4/钢尺基线）与三轴一致性结论。"],
            ["方向 C（接手）", "☐ 4090 D 本地开源 VLM（Qwen3-VL 等）实测显存与耗时记录；☐ 给 B 的 `category_prompt_list.json`；☐ 真实 `scene_real_v1` 72 格判错表（单列编造与不合理 unknown）+ 3 次重复稳定性统计。"],
        ],
        col_widths_cm=[2.6, 14.6],
        font_size=8.3,
    )

    # 六、联调风险兜底预案与组会投屏关键参考图
    add_h1(doc, "六、六大联调风险兜底预案与组会投屏参考图")
    add_table(
        doc,
        ["风险场景", "触发信号", "立刻执行的兜底办法"],
        [
            ["1. 3D 打印回件晚于 12/17", "物流或校内排队延迟超过周四晚", "先用 `scene_real_v1` 的 A4 纸 `297 mm` + 钢尺完成 2D 尺度换算（明确标注 Z 轴未独立验证），同时立刻打印一张 160×120 mm ChArUco 贴硬纸板补测，保证 12/20 联调不断档；打印件一到再补跑 3D 复核。"],
            ["2. VGGT 侧视伪面干扰 L2.5 平面拟合", "层板点云出现双层重影或帘幕状拖尾", "优先切换同批跑出的 `DA3-LARGE-1.1 (use_ray_pose=True)` 点云；若仍用 VGGT，A 先按置信度截断低分位 25%–35% 点并做统计离群滤波，几何 L2.5 用 RANSAC + 曼哈顿正交约束并过滤厚度异常的弱平面。"],
            ["3. B 跨视角同号出现串号", "相邻视角把同一物品编成不同 ID", "短周期优先采用“2D 掩码投射 3D 点云做空间质心/IoU 匹配”为主、SAM 2 视频追踪为辅；3 件物品场景下允许 B 人工复核最终编号文件并在报告中如实记录自动串号次数。"],
            ["4. 4090 D 容器 3 小时重启丢环境", "重连后虚拟环境或端口变化", "代码、模型权重与 `mars_shared/` 全部放在持久化目录 `/home/uSTUDENT_ID/` 下；`/tmp` 内轻量 venv 按已保存的 `requirements_*.txt` 约 30 秒即可恢复，建实例坚持选 1 张整卡。"],
            ["5. C 方向短时间无人能整包接手", "组会上同学课业压力大难以单人全接", "立刻启用“决议 2 方案乙”拆解：B 顺手用 5–10 类固定词表跑分割；统筹或指定一名同学只跑 `02_C方向移交/run_vlm.py`（半小时可出 3 件真图结果），本地开源 VLM 排到下周中由统筹在 4090 D 代跑一次。"],
            ["6. 真图依然存在单侧背面缺失", "圆柱或靠墙盒子背面完全没拍到点", "不在纯几何层强行硬拟合：由 L2 显式输出 `unreliable_axes`，结合 C 判出的对称形状（如圆柱）做带标记的对称补全，非对称物体向规划器输出保守包络余量并提示补拍。"],
        ],
        col_widths_cm=[3.2, 3.8, 10.2],
        font_size=8.1,
    )

    add_h2(doc, "组会投屏重点核对图（开会时指图对齐问题）")
    add_figure(
        doc,
        FIGS_DIR / "dec13_1_image4.png",
        "参考图 1（对齐 A 与几何）：VGGT 左视图的多层帘幕状伪面（下排中）与 COLMAP 缺失侧板（上排），下周联调需在原图上重点加测 DA3-Large 与置信度滤波",
        6.1,
    )
    add_figure(
        doc,
        FIGS_DIR / "dec13_4_image2.jpg",
        "参考图 2（对齐 B 与 C）：GroundingDINO 文本提示 + SAM 2 将候选从 40+ 收窄到 17 个，证明 C 提供 5–10 类精简词表对 B 至关重要",
        5.8,
    )
    add_figure(
        doc,
        FIGS_DIR / "dec02_d_image1.png",
        "参考图 3（对齐 D 与 A）：三臂标定物 6 处端面十字定义（X 120 / Y 90 / Z 60 mm），打印回件后需描黑十字槽并在 35–50 cm 柜格实拍",
        5.9,
    )

    OUT_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUT_DOCX)

    chk = Document(OUT_DOCX)
    bad = []
    for i, p in enumerate(chk.paragraphs, 1):
        cleaned = p.text.replace("logs/*.csv", "").replace("prompt_*.txt", "").replace("requirements_*.txt", "")
        if "*" in cleaned or "`" in cleaned or cleaned.startswith("#"):
            bad.append((f"p{i}", p.text[:90]))
    for ti, t in enumerate(chk.tables, 1):
        for r in t.rows:
            for c in r.cells:
                # Allow literal code comments / globs inside code blocks
                cleaned = (
                    c.text.replace("logs/*.csv", "")
                    .replace("prompt_*.txt", "")
                    .replace("requirements_*.txt", "")
                    .replace("# 12/14", "")
                    .replace("# 完整", "")
                )
                if "**" in cleaned or "`" in cleaned:
                    bad.append((f"t{ti}", c.text[:90]))
    print(f"Saved: {OUT_DOCX} ({OUT_DOCX.stat().st_size} bytes)")
    print(f"Paragraphs={len(chk.paragraphs)}, Tables={len(chk.tables)}, Images={len(chk.inline_shapes)}, Unparsed={len(bad)}")
    for b in bad:
        print("  UNPARSED:", b)


if __name__ == "__main__":
    main()

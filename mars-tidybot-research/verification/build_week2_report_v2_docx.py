"""
构建 2026-12-07 至 2026-12-13 最新完整版团队周报 Word 文档：
整合全组各方向本周实测 + Colab 公开数据集大规模定型压测 + 本地 5 大跨模块排雷 + mars-platform 基础应用框架实机验收。
输出：deliverables/MARS项目周报_20261207-20261213_完整新版.docx
"""

from __future__ import annotations

import re
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from docx import Document
from docx.shared import Pt, RGBColor, Cm, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn, nsdecls

RESEARCH_ROOT = Path(__file__).resolve().parents[1]
PROTO_ROOT = Path(__file__).resolve().parents[2] / "ai-storage-assistant"
FIGS_DIR = RESEARCH_ROOT / "verification" / "report_figs_20261213"
SHOTS_DIR = Path(__file__).resolve().parent / "local_only" / "screenshots"
EVIDENCE_SHOT_CPSAT = Path(__file__).resolve().parent / "local_only" / "cpsat.png"
OUT_DOCX = RESEARCH_ROOT / "deliverables" / "MARS项目周报_20261207-20261213_终版.docx"

NAVY = RGBColor(0x1B, 0x36, 0x5D)
SLATE = RGBColor(0x2B, 0x54, 0x7E)
DARK = RGBColor(0x1F, 0x29, 0x37)
MUTED = RGBColor(0x52, 0x60, 0x6D)
GREEN_TEXT = RGBColor(0x16, 0x65, 0x34)
WARN_TEXT = RGBColor(0x92, 0x40, 0x0E)


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = (
        [r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\simhei.ttf"]
        if bold
        else [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf"]
    )
    for fp in candidates:
        if Path(fp).exists():
            return ImageFont.truetype(fp, size)
    return ImageFont.load_default()


def build_colab_summary_chart(out_path: Path) -> Path:
    """用 Pillow 生成高分辨率双栏实测对比图（1680×740），清晰呈现重建选型与跨视角 3D 同号压倒性优势。"""
    W, H = 1680, 740
    img = Image.new("RGB", (W, H), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    f_title = load_font(26, bold=True)
    f_sub = load_font(18, bold=False)
    f_axis = load_font(17, bold=False)
    f_val = load_font(16, bold=True)
    f_leg = load_font(16, bold=False)

    # Outer subtle frame
    draw.rectangle([16, 16, W - 16, H - 16], outline=(220, 226, 233), width=2)
    draw.line([870, 36, 870, H - 36], fill=(228, 233, 240), width=2)

    # ==================== LEFT PANEL: MultiScan Real Cabinets F50 ====================
    draw.text((48, 36), "A. 真实柜体扫描（MultiScan）各模型 F50 几何准确度对比（%）", fill=(27, 54, 93), font=f_title)
    draw.text((48, 72), "越高越好（阈值 50 mm，8 视角高重叠实拍，Sim(3)-ICP 对齐真值）", fill=(82, 96, 109), font=f_sub)

    models = [
        ("DA3-LARGE (ray)", (14, 90, 117)),
        ("VGGT-1B", (59, 130, 166)),
        ("DA3-GIANT (L4)", (130, 154, 177)),
        ("MapAnything", (196, 122, 69)),
    ]
    # Legend row
    lx = 48
    ly = 112
    for label, col in models:
        draw.rectangle([lx, ly + 4, lx + 18, ly + 20], fill=col)
        draw.text((lx + 26, ly), label, fill=(31, 41, 55), font=f_leg)
        lx += 196

    # Plot area
    px0, py0, px1, py1 = 96, 168, 830, 620
    # Grid lines 0, 20, 40, 60, 80%
    for pct in (0, 20, 40, 60, 80):
        yy = int(py1 - (pct / 80.0) * (py1 - py0))
        draw.line([px0, yy, px1, yy], fill=(235, 240, 245) if pct > 0 else (140, 155, 170), width=1 if pct > 0 else 2)
        draw.text((44, yy - 10), f"{pct}%", fill=(82, 96, 109), font=f_axis)

    groups = [
        ("柜体 00011_00\n(关闭状态)", [67.4, 64.8, 62.8, 22.3]),
        ("柜体 00011_01\n(打开状态)", [69.0, 57.7, 57.9, 41.9]),
        ("大跨度柜房\n00085_00 (5.5m)", [31.8, 14.9, 23.7, 23.7]),
    ]
    group_w = (px1 - px0) / len(groups)
    bar_w = 38
    gap = 8
    for gi, (gname, vals) in enumerate(groups):
        gx_center = px0 + group_w * (gi + 0.5)
        total_w = len(vals) * bar_w + (len(vals) - 1) * gap
        bx0 = gx_center - total_w / 2
        for bi, v in enumerate(vals):
            x0 = int(bx0 + bi * (bar_w + gap))
            x1 = x0 + bar_w
            bh = int((v / 80.0) * (py1 - py0))
            y0 = py1 - bh
            col = models[bi][1]
            draw.rectangle([x0, y0, x1, py1], fill=col)
            txt = f"{v:.1f}"
            tw = draw.textbbox((0, 0), txt, font=f_val)[2]
            draw.text((x0 + (bar_w - tw) / 2, y0 - 24), txt, fill=col if bi == 0 else (55, 65, 81), font=f_val)
        # X label (2 lines centered)
        for li, line in enumerate(gname.split("\n")):
            tw = draw.textbbox((0, 0), line, font=f_axis)[2]
            draw.text((gx_center - tw / 2, py1 + 14 + li * 24), line, fill=(31, 41, 55), font=f_axis)

    f_foot = load_font(15, bold=False)
    draw.text(
        (48, 694),
        "结论：DA3-LARGE-1.1 在三组真实柜体均居第一；MapAnything 货架裸尺度错差 +166%~+585%。",
        fill=(14, 90, 117),
        font=f_foot,
    )

    # ==================== RIGHT PANEL: Seg Vocab F1 & Cross-View 3D ID ====================
    rx = 905
    draw.text((rx, 36), "B. 分割词表 F1 与真实货架跨视角同号保持率（%）", fill=(27, 54, 93), font=f_title)
    draw.text((rx, 72), "BOP-HOPE 20 帧词表消融（thr=0.25）+ BOP-RU-APC 6 货架跨帧关联", fill=(82, 96, 109), font=f_sub)

    items = [
        ("【BOP-HOPE 词表 F1 消融（GroundingDINO + SAM 2.1）】", None, None),
        ("宽泛 4 词表 (broad)", 45.5, (186, 126, 86)),
        ("10 类细化词表 (shelf_10class)", 78.5, (74, 134, 168)),
        ("6 类精简词表 (mars_6class，定型)", 84.5, (14, 90, 117)),
        ("【BOP-RU-APC 真实货架跨视角同号（39 条真值关联）】", None, None),
        ("路线 1：2D 邻帧 IoU 追踪（33 次串号）", 15.4, (180, 55, 50)),
        ("路线 2：2D 掩码投射 3D 点云（0 次串号）", 100.0, (21, 107, 69)),
        ("【Colab L4 本地开源 VLM（Qwen2.5-VL-7B BF16）】", None, None),
        ("15 次真实物品调用 JSON 解析成功率", 100.0, (43, 84, 126)),
        ("3 次重复调用字段一致率（需 3×投票）", 75.0, (166, 104, 42)),
    ]

    bar_x0 = 915
    bar_max_w = 640
    cy = 128
    for label, val, col in items:
        if val is None:
            cy += 8
            draw.text((rx, cy), label, fill=(27, 54, 93), font=f_val)
            cy += 34
        else:
            draw.text((bar_x0, cy), label, fill=(31, 41, 55), font=f_leg)
            cy += 24
            # Track background
            draw.rectangle([bar_x0, cy, bar_x0 + bar_max_w, cy + 24], fill=(238, 242, 247))
            bw = int((val / 100.0) * bar_max_w)
            draw.rectangle([bar_x0, cy, bar_x0 + max(bw, 4), cy + 24], fill=col)
            draw.text((bar_x0 + bar_max_w + 14, cy + 2), f"{val:.1f}%", fill=col, font=f_val)
            cy += 38

    draw.text(
        (rx, 694),
        "结论：6 类精简词表 + 3D 投射同号（100%）+ 本地 7B 三次投票与硬规则后处理全部定型。",
        fill=(21, 107, 69),
        font=f_foot,
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "PNG")
    return out_path


def build_mobile_pair_figure(out_path: Path) -> Path:
    """将两张修复后的 390×844 移动端实机截图并排合成高清展示图。"""
    p1 = SHOTS_DIR / "step_41_shot_1_mobile_fix_dorm.png"
    p2 = SHOTS_DIR / "step_41_shot_2_mobile_fix_overlay.png"
    im1 = Image.open(p1).convert("RGB")
    im2 = Image.open(p2).convert("RGB")

    # Normalize heights
    th = 760
    im1 = im1.resize((int(im1.width * th / im1.height), th), Image.Resampling.LANCZOS)
    im2 = im2.resize((int(im2.width * th / im2.height), th), Image.Resampling.LANCZOS)

    pad = 40
    gap = 48
    cap_h = 48
    W = pad * 2 + im1.width + im2.width + gap
    H = pad + th + cap_h + 24
    canvas = Image.new("RGB", (W, H), (247, 249, 252))
    draw = ImageDraw.Draw(canvas)
    f_cap = load_font(18, bold=True)

    x1 = pad
    x2 = pad + im1.width + gap
    y0 = pad - 8

    for im, xx, cap in [
        (im1, x1, "移动端 390×844：宿舍单格三臂标杆场景"),
        (im2, x2, "移动端 390×844：4090 D 原机位实拍叠图核对"),
    ]:
        draw.rectangle([xx - 3, y0 - 3, xx + im.width + 3, y0 + im.height + 3], outline=(203, 213, 225), width=3)
        canvas.paste(im, (xx, y0))
        tw = draw.textbbox((0, 0), cap, font=f_cap)[2]
        draw.text((xx + (im.width - tw) / 2, y0 + im.height + 16), cap, fill=(27, 54, 93), font=f_cap)

    canvas.save(out_path, "PNG")
    return out_path


# ==================== DOCX Helpers ====================
def set_run_font(run, font_name="微软雅黑", east_asia="微软雅黑", size_pt=9.8, bold=False, color=DARK, italic=False):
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
                    set_run_font(p.add_run(sub[1:-1]), "Consolas", "微软雅黑", max(8.3, size - 0.5), True, color)
                else:
                    set_run_font(p.add_run(sub), size_pt=size, bold=True, color=color)
        elif part.startswith("`") and part.endswith("`"):
            set_run_font(p.add_run(part[1:-1]), "Consolas", "微软雅黑", max(8.3, size - 0.5), bold, SLATE if not bold else color)
        else:
            set_run_font(p.add_run(part), size_pt=size, bold=bold, color=color)


def shade_cell(cell, hex_color: str):
    cell._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>'))


def set_cell_margins(cell, top=65, bottom=65, left=85, right=85):
    cell._tc.get_or_add_tcPr().append(
        parse_xml(
            f'<w:tcMar {nsdecls("w")}>'
            f'<w:top w:w="{top}" w:type="dxa"/><w:bottom w:w="{bottom}" w:type="dxa"/>'
            f'<w:left w:w="{left}" w:type="dxa"/><w:right w:w="{right}" w:type="dxa"/>'
            f'</w:tcMar>'
        )
    )


def add_banner(doc, title: str, subtitle: str, note: str):
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    shade_cell(cell, "1B365D")
    set_cell_margins(cell, top=155, bottom=155, left=195, right=195)
    cell._tc.get_or_add_tcPr().append(
        parse_xml(
            f'<w:tcBorders {nsdecls("w")}><w:top w:val="none"/><w:left w:val="none"/>'
            f'<w:bottom w:val="none"/><w:right w:val="none"/></w:tcBorders>'
        )
    )
    p1 = cell.paragraphs[0]
    p1.paragraph_format.space_before = Pt(0)
    p1.paragraph_format.space_after = Pt(4)
    set_run_font(p1.add_run(title), size_pt=14.8, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))

    p2 = cell.add_paragraph()
    p2.paragraph_format.space_before = Pt(0)
    p2.paragraph_format.space_after = Pt(3)
    set_run_font(p2.add_run(subtitle), size_pt=9.5, color=RGBColor(0xD9, 0xE6, 0xF5))

    p3 = cell.add_paragraph()
    p3.paragraph_format.space_before = Pt(2)
    p3.paragraph_format.space_after = Pt(0)
    set_run_font(p3.add_run(note), size_pt=9.1, color=RGBColor(0xFD, 0xE6, 0x8A))

    doc.add_paragraph().paragraph_format.space_after = Pt(3)


def add_h1(doc, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(4.5)
    p.paragraph_format.keep_with_next = True
    p._p.get_or_add_pPr().append(
        parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="8" w:space="3" w:color="1B365D"/></w:pBdr>')
    )
    set_run_font(p.add_run(text), size_pt=12.2, bold=True, color=NAVY)


def add_h2(doc, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(8.5)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    set_run_font(p.add_run(text), size_pt=10.8, bold=True, color=SLATE)


def add_body(doc, text: str, size=9.7):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(1.5)
    p.paragraph_format.space_after = Pt(4.2)
    p.paragraph_format.line_spacing = 1.38
    add_rich(p, text, size=size)


def add_box(doc, title: str, lines: list[str], bg="EEF4FB", border="2B547E", title_color=NAVY):
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    shade_cell(cell, bg)
    set_cell_margins(cell, top=85, bottom=85, left=145, right=125)
    cell._tc.get_or_add_tcPr().append(
        parse_xml(
            f'<w:tcBorders {nsdecls("w")}>'
            f'<w:top w:val="none"/><w:right w:val="none"/><w:bottom w:val="none"/>'
            f'<w:left w:val="single" w:sz="20" w:space="0" w:color="{border}"/>'
            f'</w:tcBorders>'
        )
    )
    p0 = cell.paragraphs[0]
    p0.paragraph_format.space_after = Pt(3)
    add_rich(p0, f"**{title}**", size=9.6, color=title_color)
    for idx, ln in enumerate(lines):
        p = cell.add_paragraph()
        p.paragraph_format.space_after = Pt(2 if idx < len(lines) - 1 else 0)
        p.paragraph_format.line_spacing = 1.35
        add_rich(p, ln, size=9.2, color=DARK)
    doc.add_paragraph().paragraph_format.space_after = Pt(3)


def add_table(doc, headers: list[str], rows: list[list[str]], col_widths_cm: list[float] | None = None, font_size=8.2):
    tbl = doc.add_table(rows=len(rows) + 1, cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.style = "Table Grid"
    for c_idx, h in enumerate(headers):
        cell = tbl.rows[0].cells[c_idx]
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        shade_cell(cell, "1B365D")
        set_cell_margins(cell, top=58, bottom=58, left=68, right=68)
        if col_widths_cm:
            cell.width = Cm(col_widths_cm[c_idx])
        p = cell.paragraphs[0]
        p.paragraph_format.line_spacing = 1.15
        add_rich(p, h, size=font_size, color=RGBColor(0xFF, 0xFF, 0xFF), bold=True)

    for r_idx, row in enumerate(rows):
        for c_idx, val in enumerate(row):
            cell = tbl.rows[r_idx + 1].cells[c_idx]
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            if r_idx % 2 == 1:
                shade_cell(cell, "F4F7FA")
            set_cell_margins(cell, top=54, bottom=54, left=68, right=68)
            if col_widths_cm:
                cell.width = Cm(col_widths_cm[c_idx])
            p = cell.paragraphs[0]
            p.paragraph_format.line_spacing = 1.2
            add_rich(p, val, size=font_size, color=DARK)

    doc.add_paragraph().paragraph_format.space_after = Pt(4)


def add_figure(doc, img_path: Path, caption: str, width_inches: float = 6.2):
    p_img = doc.add_paragraph()
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_img.paragraph_format.space_before = Pt(3.5)
    p_img.paragraph_format.space_after = Pt(2)
    p_img.paragraph_format.keep_with_next = True
    p_img.add_run().add_picture(str(img_path), width=Inches(width_inches))

    p_cap = doc.add_paragraph()
    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_cap.paragraph_format.space_before = Pt(0)
    p_cap.paragraph_format.space_after = Pt(6)
    set_run_font(p_cap.add_run(caption), size_pt=8.7, color=MUTED, italic=True)


def main():
    fig_colab = build_colab_summary_chart(FIGS_DIR / "fig_colab_benchmark_20261213.png")
    fig_mobile = build_mobile_pair_figure(FIGS_DIR / "fig_mars_mobile_pair.png")

    doc = Document()
    for s in doc.sections:
        s.top_margin = Cm(1.75)
        s.bottom_margin = Cm(1.75)
        s.left_margin = Cm(1.85)
        s.right_margin = Cm(1.85)
        p = s.footer.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        set_run_font(p.add_run("MARS 项目周报（第 2 周完整更新版：2026-12-07 至 2026-12-13）"), size_pt=8.1, color=MUTED)

    add_banner(
        doc,
        "MARS 项目周报（第 2 周完整版：2026 年 12 月 7 日 — 12 月 13 日）",
        "项目名称：MARS 多模态感知与三维重建智能收纳系统（北京邮电大学 2026 级雏雁计划）",
        "指导教师：鲁鹏 副教授  |  团队成员：贺虹博、杨士杰、杜晟铭、耿東轩、郭瑞鑫  |  阶段节点：视觉攻坚定型实测与基础应用框架落地",
    )

    # ==================== 一、本周总体进展摘要 ====================
    add_h1(doc, "一、本周总体进展与技术路线定型")
    add_body(
        doc,
        "本周是视觉攻坚阶段全面收口并提前打通下游核心引擎的一周。全组首先完成了 A（点云重建）、B（物品分割）、C（多模态物理属性）、D（尺度标定物）以及几何转换（点云 → 简化三维 CAD）五个方向的单点基准验证；随后在周末一口气完成了四项关键落地工作：第一，在 Google Colab（Tesla T4 / NVIDIA L4 22 GB）上用 ETH3D、MultiScan 真实柜体、BOP-RU-APC 真实货架与 BOP-HOPE 完成大规模横评，彻底锁定全链路选型；第二，直接用校内 RTX 4090 D 真实前馈点云跑通跨模块联调，挖出并修复了 5 项严重衔接缺陷；第三，按照立项书核心指标搭建并升级了独立可运行的基础应用框架 `mars-platform`，将规划器升级为 **OR-Tools CP-SAT 精确整数求解器（27–32 ms 求得最优解）**，一次性补齐 **固定不动物品锁位**、**Running Buffers 临时缓冲区搬移顺序**、**自然语言偏好规则引擎（草稿 → 人工确认生效）** 以及 **真柜离线一键导入工具**；第四，完成 10 项全链路自动化测试（10/10 通过）与桌面/移动端实机浏览器验收，为期末前大幅减负、聚焦真机实拍与研究性问题腾出了充足空间。",
    )

    add_table(
        doc,
        ["模块 / 方向", "本周主要完成内容", "关键实测指标", "当前缺口"],
        [
            [
                "A：点云重建",
                "完成本地真柜 7 帧 VGGT vs COLMAP 对比、4090 D 合成基准，以及 Colab 3 类公开数据集 5 模型大规模横评",
                "真柜覆盖率 VGGT **94.7%** vs COLMAP 20.5%；MultiScan 真实柜体 **`DA3-LARGE-1.1 (ray_pose)` 第一**（F50 67.4%–69.0%，大跨度 ATE 123.5 mm 远胜 VGGT 903.7 mm 与 Giant 743.5 mm）",
                "缺宿舍无压缩带物品原图 `scene_real_v1` 做最终真柜验收",
            ],
            [
                "B：物品分割\n（杜晟铭）",
                "4090 D BOP-HOPE 40 帧三方法对比 + Colab 18 组词表阈值消融 + BOP-RU-APC 6 货架 3D 跨视角同号",
                "6 类词表（`thr=0.25`）F1 **84.5%**、P 87.7%、R 81.5%、mIoU **0.907**；6 货架跨视角同号：2D IoU 15.4%（33 串号）→ **3D 投射 100.0%（0 串号）**",
                "待 `scene_real_v1` 到位后补测真实宿舍杂物掩码",
            ],
            [
                "几何转换：\nL2 + L2.5",
                "纯 numpy L2 包围盒算法验证 + 跨模块新写三阶段去飞点、`pixel_to_3d_map` 与 `l25_cabinet_fit` 柜体参数化",
                "σ=1.5 mm 方块误差压至 **0.2 mm**；三阶段滤波去天空飞点 **96.2%–99.9%**；自动纠 31° 俯仰倾斜，4090 D 柜格三轴内径误差 **<0.7%**；向量化提速 **6.6–15.8×**",
                "待真实宿舍柜格与 B 真实掩码联合检验总传导误差",
            ],
            [
                "C：多模态属性",
                "完成 `qwen3-vl-plus` / ChatGPT 移交包整理 + Colab L4 补齐原生 BF16 `Qwen2.5-VL-7B-Instruct` 15 次实测与清洗代码",
                "本地 7B 显存 **15.66 GB**、19.34 s/次、JSON 解析 **100%（15/15）**；定位 25.0% 翻转率与 2 类固定违规，已落地“3 次投票 + P1.1 硬规则后处理”",
                "原负责同学已转几何方向，需组会明确接手人跑真实宿舍图",
            ],
            [
                "D：尺度标定",
                "三臂不等长 3D 标定物水密 STL（`120×90×60 mm`）、打印作业单、卡尺复测表与标定/验算严格分离口径",
                "STL 332 面水密（`25,968 mm³`）；实证 MapAnything 货架裸猜误差 **+166%–+585%**，坐实物理标定物不可省略；已集成三臂 10% 各向异性告警",
                "3D 打印送打回件与游标卡尺 3×3 实测待执行",
            ],
            [
                "系统集成与\n基础应用框架",
                "搭建 `mars-platform` 全链路框架：升级 OR-Tools CP-SAT 精确求解器、固定件锁位、Running Buffers 搬移顺序、自然语言规则（草稿→确认）、SQLite 可撤回台账、本地 Three.js 工作台及真柜离线导入 CLI",
                "`pytest` **10/10 通过（3.82 s）**；CP-SAT 最优解耗时 **27.9–31.4 ms**、碰撞 **0 处**、缓冲区峰值 **1 件**；桌面（1440×900）与移动端（390×844）实机浏览 0 报错、0 溢出",
                "待线下拍完真实宿舍原图 `scene_real_v1` 离线一键导入核验真柜误差",
            ],
        ],
        col_widths_cm=[2.4, 5.2, 6.2, 3.5],
        font_size=8.0,
    )

    add_box(
        doc,
        "本周实测锁定的 MARS 全链路技术架构（已固化进 mars-platform 代码）",
        [
            "1. **三维重建**：主用 **`DA3-LARGE-1.1 (use_ray_pose=True)`**（真实柜体精度、速度与抗漂移综合最优）；商用合规备选 **`VGGT-1B`**（局部内壁噪声最薄，RMSE 1.7–4.3 mm）；**淘汰 `MapAnything`**（真实货架裸尺度错差 +166%–+585%）。",
            "2. **伪面清洗与空间参数化**：统一前置 **三阶段滤波**（置信度底分位 + 2D 深度跳变 + 3D 体素密度）剔除天空与帘幕飞点，再由 **L2.5 柜体参数化**自动纠正相机俯仰倾斜并提取规范柜内坐标系，物品用 **向量化 L2 OBB + 圆柱对称深度补全**。",
            "3. **分割与跨视角同号**：固定 **`GroundingDINO + SAM 2.1`** 配合 6 类精简词表（`box. bottle. can. bag. package. cup.`，`box_threshold=0.25`），跨视角同号彻底放弃 2D 追踪，统一走 **2D 掩码内缩投射 3D 点云**（保持率 100%）。",
            "4. **尺度标定与物理属性**：严格使用角色 D **三臂 120×90×60 mm 标定物**（或 A4 临时基线）显式传参，禁用单位猜测；多模态 VLM 采用本地 **Qwen2.5-VL-7B-Instruct + 3 次多数投票 + P1.1 硬规则后处理**，并结合前端「草稿箱审核」人工确认入库。",
        ],
        bg="ECFDF5",
        border="16A34A",
        title_color=GREEN_TEXT,
    )

    # ==================== 二、各方向本周详细研发与实测 ====================
    add_h1(doc, "二、各方向本周研发与实测进展")

    # 2.1 方向 A
    add_h2(doc, "1. 方向 A（三维点云重建）：真柜对比 + Colab 多数据集 5 模型定型横评")
    add_body(
        doc,
        "本周方向 A 先后完成了三层递进实验：一是在本地 RTX 5060 笔记本上用 7 张真实木柜照片（`scene_v2`，210×280 微信压缩无 EXIF）对比前馈模型 VGGT-1B 与传统 COLMAP 4.2.1；二是在校内 RTX 4090 D 上跑通 8 视角合成柜格四模型基准；三是在 Google Colab（T4 / L4）上拉取 ETH3D 激光真值、MultiScan 真实手机/iPad 柜体扫描与 BOP-RU-APC 真实杂物货架，对 5 套重建配置进行了大规模同口径压测。",
    )
    add_body(
        doc,
        "本地真柜 7 帧实测中，COLMAP 原生分辨率直接注册失败，4 倍上采样并放宽阈值后耗时 **130 s** 仅产出 **8,533** 个稠密点，柜格投影覆盖率 **20.5%**（侧板几乎全空）；VGGT-1B 原生直出 **145.8 万点**、前向 **18.1 s**、覆盖率 **94.7%**（领先 4.6 倍），但侧视图暴露了多层帘幕状伪面且竖拍 `crop` 模式裁掉上下各 12.5%。随后的 Colab 真实公开数据集压测进一步拉开了各前馈模型的差距：",
    )

    add_table(
        doc,
        ["公开真实场景（8 帧）", "VGGT-1B", "DA3-LARGE-1.1\n(ray_pose)", "DA3-GIANT-1.1\n(L4 1.15B)", "MapAnything\n(Apache 2.0)"],
        [
            ["`eth3d_pipes`（激光真值）", "ATE 18.9 mm\nF50 74.5% / out 5.3%", "ATE 11.5 mm\nF50 73.0% / out 4.8%", "**ATE 8.9 mm**\n**F50 79.6% / out 2.0%**", "裸尺度 **+37.4%**\nATE 81.2 / F50 66.1%"],
            ["`multiscan_00011_00`（真实柜体关）", "ATE **16.2 mm**\nF50 64.8% / out 0.0%", "Ch **78.2 mm**\n**F50 67.4%** / out 0.0%", "ATE 16.2 mm\nF50 62.8% / Ch 93.7", "裸尺度 **+22.7%**\nATE 205.4 / F50 22.3%"],
            ["`multiscan_00011_01`（真实柜体开）", "ATE 18.8 mm\nF50 57.7% / out 0.6%", "Ch **72.6 mm**\n**F50 69.0%** / out 0.0%", "ATE 13.2 mm\nF50 57.9% / Ch 154.5", "裸尺度 **+11.7%**\nATE 183.8 / F50 41.9%"],
            ["`multiscan_00085_00`（5.5 m 柜房）", "ATE 903.7 mm（漂移）\nF50 14.9% / out 49.2%", "**ATE 123.5 mm**\n**F50 31.8% / out 6.7%**", "ATE 743.5 mm（漂移）\nF50 23.7% / out 11.1%", "ATE 284.2 mm\nF50 23.7%"],
            ["`ruapc_bin_000002/03`（真实货架）", "med 14.6–30.5 mm\nF20 19.6–23.1%", "**med 6.9–11.1 mm**\n**F20 33.2%**", "—（未测）", "裸尺度 **+166% ~ +585%**\n（绝对尺度严重失效）"],
        ],
        col_widths_cm=[4.2, 3.3, 3.4, 3.2, 3.2],
        font_size=7.8,
    )

    add_figure(
        doc,
        PROTO_ROOT / "role_a_recon" / "outputs" / "comparison_4models_8views.png",
        "图 1：校内 RTX 4090 D 8 视角合成柜格正视点云对比（从左到右：真值 GT / VGGT-1B / MapAnything / DA3-LARGE-1.1）",
        6.1,
    )
    add_figure(
        doc,
        fig_colab,
        "图 2：本周 Colab（T4/L4）公开真实数据集全链路实测汇总（左：MultiScan 真实柜体 F50；右：词表消融、3D 跨视角同号与本地 7B VLM）",
        6.35,
    )

    # 2.2 方向 B
    add_h2(doc, "2. 方向 B（物品分割与跨视角同号｜杜晟铭）：词表定型与 3D 投射 100% 同号")
    add_body(
        doc,
        "B 方向先在校内 4090 D 上完成了 BOP-HOPE 验证集 40 帧（600 个可见实例）的三方法横评：GroundingDINO + SAM 2 将候选数从 SAM 2 自动撒点的 1,502 压至 704，精度翻倍至 **75.4%**、召回 **88.5%**、mIoU **0.899**，每帧多余误检控制在 2–8 个（FastSAM 虽快但候选达 2,604 个、精度仅 22.1%）。随后在 Colab 上追加了 3 组词表 × 3 档阈值消融以及 6 个 BOP-RU-APC 真实杂物货架序列（39 条跨帧真值关联）的跨视角同号实测：",
    )
    add_table(
        doc,
        ["评测项", "对比方案", "核心结果", "工程定型结论"],
        [
            ["BOP-HOPE 20 帧\n词表与阈值消融", "`broad`（4 宽泛词）\n`shelf_10class`（10 类）\n**`mars_6class`（6 类，thr=0.25）**", "F1 45.5%（P 60.6 / R 36.4）\nF1 78.5%（P 81.8 / R 75.5）\n**F1 84.5%（P 87.7 / R 81.5 / mIoU 0.907）**", "锁定 6 类精简词表 + `box_threshold=0.25`（在真实货架上召回 91.7%–100%）"],
            ["BOP-RU-APC 6 货架\n跨视角同号（39 关联）", "路线 1：2D 邻帧掩码 IoU\n**路线 2：2D 掩码投射 3D 点云**", "保持率 **15.4%**（33 次串号）\n**保持率 100.0%（0 次串号）**", "放弃 2D 追踪，强制走“2D 掩码内缩 1 px + 深度跳变裁剪 → 3D 空间聚类同号”"],
        ],
        col_widths_cm=[3.2, 4.6, 4.7, 4.8],
        font_size=8.1,
    )
    add_figure(
        doc,
        FIGS_DIR / "dec13_4_image2.jpg",
        "图 3：方向 B 在 BOP-HOPE 实测的 GroundingDINO（6 类文本提示）+ SAM 2 同帧输出（背景误检基本消除）",
        5.8,
    )

    # 2.3 几何转换方向
    add_h2(doc, "3. 几何转换方向（点云 → L2 + L2.5）：单点验证闭环并补齐真实点云 L2.5 拟合")
    add_body(
        doc,
        "原 C 方向同学在移交多模态首阶段资产后，本周转攻“点云 → 简化三维 CAD”，明确将项目范围聚焦于 **L2（物品有向包围盒 + 六面中位数平面精修 + 曲面跳过）** 与 **L2.5（柜体内壁参数化）**，不做缺乏工程收益的 L4 特征树。纯 numpy 交付包 `mars_l2` 在高斯噪声 σ=1.5 mm 下把方块误差从 +9 mm 压至 **0.2 mm**，BOP 模拟单视角 0.99%、8 视角 1.99%，STL 回读偏差 0.000000 mm；同时发现单视角圆柱仅拍一侧时深度缩水 61.8%，必须在几何侧挂遮挡告警并引入 C 方向形状先验。",
    )
    add_body(
        doc,
        "在跨模块联调中，我们进一步新建了 `pixel_to_3d_map.py` 与 `l25_cabinet_fit.py` 并在两组 4090 D 真实前馈点云上跑通全自动 **L2.5 柜体参数化**：经三阶段滤波剔除 **96.2%–99.9%** 天空/背景飞点后，算法自动识别地板与竖墙曼哈顿主方向，一次性纠正了 DA3-LARGE-1.1 达 **31.0°** 的俯仰倾斜，提取出规范右手柜体坐标系（X 宽 / Y 深 / Z 高），VGGT-1B 柜格内宽/内深/内高误差仅 **-1.6 / -2.2 / -3.1 mm（<0.7%）**，DA3-LARGE-1.1 仅 **+2.0 / -1.4 / +1.2 mm（<0.5%）**。同时把 L2 物品去噪改为前置体素降采样 + 向量化 27 邻域滤波，20 万点提速 **6.6×**（6.59 s → 0.99 s），6.8 万点提速 **15.8×**（1.79 s → 0.11 s），并实现了 `shape=='圆柱'` 触发 Y 轴遮挡告警时的对称深度补全。",
    )

    # 2.4 方向 C
    add_h2(doc, "4. 方向 C（多模态物理属性）：补齐本地开源 7B VLM 实测与 P1.1 清洗兜底")
    add_body(
        doc,
        "在移交包 `02_C方向移交/`（含 `run_vlm.py`、P1→P1.1 提示词、`vlm_schema.json`、72 行判错表及 `qwen3-vl-plus` 8 次实测）基础上，本周在 Colab L4 上直接补齐了此前缺失的“本地开源多模态大模型实测”：以原生 `bfloat16` 加载 **`Qwen/Qwen2.5-VL-7B-Instruct`**（显存 **15.66 GB**，校内 24 GB 4090 D 可轻松部署），使用 `prompt_P1_1_strict.txt` 对 5 件真实 BOP-HOPE 日用品各连跑 3 次（共 15 次、平均 **19.34 s/次**）。",
    )
    add_body(
        doc,
        "实测显示 15/15（**100%**）输出合法 JSON 且全部准确识别出食品包装与长方体，但 3 次重复调用的字段翻转率仍达 **25.0%（10/40）**，且全部 15 次均固定触发两类 P1.1 违规（`no_stack_above=null` 漏填 `unknown_reason` 共 15 次；把 `orientation_constraint` / `stable_poses` 等推断字段错标为 `photo_visible` 共 24 次）。因此我们已将 **“字段级来源强纠 + 缺 `unknown_reason` 自动补标 + 3 次重复多数投票”** 写死在 `mars_core/stage_c_vlm.py` 后处理中，确保喂给规划器的物理约束稳定无矛盾。",
    )

    # 2.5 方向 D
    add_h2(doc, "5. 方向 D（尺度标定物）：水密模型定稿与多组实证闭环")
    add_body(
        doc,
        "方向 D 已完成三臂不等长直角标定物（X=120 / Y=90 / Z=60 mm，10×10 mm 方截面，端面 0.6 mm 十字刻线）的水密 STL 建模（332 面，`watertight=true`，免支撑平放打印）、打印作业单、游标卡尺 3×3 复测表以及标定边/验算边严格分离的误差口径模板。本周 Colab 实测表明，即便是自带米制先验的 MapAnything，在真实货架格口上裸猜绝对尺寸也会偏大 +166% 至 +585%，彻底证明方向 D 物理标定物是整条流水线毫米级精度的硬底线。目前软件侧三臂标定算法与 10% 各向异性自动告警已在 `mars_core/stage_d_calibrate.py` 集成完毕，待下周 3D 打印回件与卡尺复测到位即可直接输出真柜毫米误差表。",
    )
    add_figure(
        doc,
        FIGS_DIR / "dec02_d_image1.png",
        "图 4：方向 D 三臂不等长直角标定物尺寸定义（X=120 / Y=90 / Z=60 mm，消除对称歧义并补齐 Z 轴高度检校）",
        5.8,
    )

    # ==================== 三、跨模块排雷与基础应用框架落地 ====================
    add_h1(doc, "三、跨模块排雷与基础应用框架（mars-platform）落地")

    add_h2(doc, "1. 本地真实点云跨模块联调消除的 5 项严重隐患")
    add_table(
        doc,
        ["隐患与级别", "联调实测暴露的故障现象", "已落地的代码修复与效果"],
        [
            ["1. 坐标系与倾斜冲突\n（致命）", "Role A 输出相机0 OpenCV 系（Y 向下、DA3-Large 倾角 **31.0°**），直喂 `l2_obb` 致 Y/Z 互换甚至 `dims_world=None` 断链", "L2.5 自动估地板法向与曼哈顿水平主轴，转换后 **100% 轴吸附**，柜格三轴误差压至 **<0.7%**"],
            ["2. 自动猜单位错标\n（高危）", "`diag < 10 -> ×1000` 启发式在真实前馈点云上全线翻车（VGGT -37.6%、DA3 -36.4%、MA +166%）", "彻底废止单位猜测，接口强制显式传入 Role D 标定系数 `scale_mm_per_unit`"],
            ["3. 掩码飞桥与误判曲面\n（高危）", "原始 2D 掩码直投 3D 边缘深度拖尾拉爆物品宽 +102~+1539 mm；背面遮挡导致方盒误判曲面跳过精修", "`pixel_to_3d_map` 加 1 px 内缩 + 跳变滤波 + 边界钳位防崩溃；物品 OBB 改非对称分位裁剪"],
            ["4. 高点数去噪瓶颈\n（性能）", "双层 Python 循环去噪在 20 万点上耗时 **6.59 s**", "改为前置体素降采样 + 纯 NumPy 向量化 27 邻域滤波，提速 **6.6×–15.8×**"],
            ["5. 外包 OBB 混入板厚\n（标定）", "用整柜外包极值估尺度混入 20 mm 板厚，系统性偏小 5%–20%", "三轴检验统一改由 D 三臂标定物或 L2.5 内壁平面间距计算"],
        ],
        col_widths_cm=[3.2, 7.0, 7.1],
        font_size=8.0,
    )

    add_h2(doc, "2. MARS 基础应用框架（mars-platform）架构与实机验收")
    add_body(
        doc,
        "在上述架构与排雷全部收口后，我们已在本地独立目录 `mars-platform` 搭建并实机验收了完整基础应用框架。系统不仅串联了上游感知全链路，还直接落地了立项申请书中的全部核心下游创新点——包括 **OR-Tools CP-SAT 精确三维求解器**、**固定不动物品锁位避让**、**Running Buffers 临时缓冲区搬移序列**、**自然语言偏好规则双源隔离（`LLM_DRAFT` → `USER_CONFIRMED`）** 以及 **真柜离线一键导入 CLI**，并预置校内 4090 D 实测 `DA3-LARGE-1.1`、`VGGT-1B` 与宿舍 45 cm 三臂标杆三大场景：",
    )
    add_table(
        doc,
        ["层级", "核心文件", "已实现并验证的功能"],
        [
            ["全链路感知与\n求解核心\n`mars_core/`", "`schemas.py`、`stage_a/b/d/c`、`stage_geom_l2_l25.py`、`stage_planner.py`、`stage_rules.py`、`ingest_real_scene.py`", "串联 A 像素反查 → B 6 类词表与 3D 同号 → D 三臂/A4 标定 → 三阶段滤波 + L2.5 + L2 → C 3×投票与 P1.1 清洗 → **OR-Tools CP-SAT 精确求解（27–32 ms 最优解）**，支持固定插排锁位、Running Buffers 临时缓冲区搬移步骤、中文自然语言偏好解析冲突检校与离线真柜一键导入"],
            ["服务与台账层\n`backend/`", "`main.py`、`storage.py`", "提供场景查询、实时重跑 L2.5、策略重规划、自然语言规则解析/确认/移除、草稿箱属性修改与入库确认、取出/借出/归还登记与**一键撤回上一步**、手机原图无损上传接口"],
            ["三维前端工作台\n`frontend/`", "`index.html`、`app.js`、`styles.css`、`vendor/three/`", "本地加载 Three.js 0.187.0 零外链依赖；支持整理前/后平滑动画、真实 4090 D 彩色点云叠加、原机位实拍底图半透明核对、开盖净空线框实时联动、自然语言偏好草稿确认、三维点击复核与移动端 390 px 响应式适配"],
            ["自动化与实机验收\n`tests/`", "`test_mars_platform.py`、`docs/scene_real_v1_gt_template.json`", "10 项单元与真实 4090 D 端到端集成测试 **10/10 全通过（3.82 s）**；内置浏览器实测输入「药品盒上方留空120mm，马克杯每天用放最前排」→ 2 条草稿规则 → 确认生效后 3D 净空线框实时拉高且碰撞保持 0 处，桌面与移动端均 **0 报错、0 失败请求、0 横向溢出**"],
        ],
        col_widths_cm=[2.6, 5.1, 9.6],
        font_size=8.0,
    )

    add_figure(
        doc,
        SHOTS_DIR / "step_4_shot_2_desktop_pointcloud.png",
        "图 5：mars-platform 桌面端实机截图——DA3-LARGE-1.1 4090 D 真实彩色点云叠加、L2.5 柜体参数化与 5 项物理约束全通过校验",
        6.25,
    )
    add_figure(
        doc,
        SHOTS_DIR / "step_34_shot_2_desktop_fix_photo_overlay.png",
        "图 6：mars-platform 桌面端「原机位核对」模式——实拍底图（含地面 A4 标定纸）半透明叠加对齐三维参数化柜格与排布结果",
        6.25,
    )
    add_figure(
        doc,
        EVIDENCE_SHOT_CPSAT,
        "图 7：mars-platform 下游核心引擎实机验收——OR-Tools CP-SAT 最优解（31.4 ms、缓冲区峰值 1 件）、固定插排锁位与自然语言规则确认后 120 mm 开盖净空实时联动",
        6.25,
    )
    add_figure(
        doc,
        fig_mobile,
        "图 8：mars-platform 移动端（390×844）实机适配验收——左：宿舍 45 cm 三臂标杆场景；右：4090 D 原机位实拍叠图核对",
        6.0,
    )

    # ==================== 四、当前仍存在的真实缺口（排除已完成工程项） ====================
    add_h1(doc, "四、当前仅剩的真实缺口与风险")
    add_body(
        doc,
        "随着模型选型、跨模块排雷以及 CP-SAT / 规则引擎 / 离线导入脚手架全部落盘验收，项目在纯代码工程侧已经没有阻塞。目前真正尚未闭合的只剩下**需要线下物理操作或人机协同研究判断**的 3 项硬缺口：",
    )
    add_table(
        doc,
        ["序号", "真实缺口（纯脚本无法替代）", "为什么重要", "处理策略"],
        [
            ["1", "**尚无 1 组无压缩真实宿舍带物品原图与封存卷尺真值（`scene_real_v1`）**", "目前所有误差数字均来自合成柜格或公开集，必须拿真实宿舍手机实拍验证全链路落地误差", "下周一（12/14）集中一次拍完并封存卷尺真值，用已写好的 `ingest_real_scene` CLI 离线导入工作台直接出误差表"],
            ["2", "**方向 D 三臂标定物 3D 打印回件与游标卡尺复测尚未落地**", "决定能否在真实宿舍环境下独立检校 Z 轴拉伸误差并与 A4 基线形成对比实验", "下周一直接网单送打 3 件哑光 PLA（不卡主线进度），回件后做卡尺 3×3 复测并补拍一次 `scene_real_v2`"],
            ["3", "**真实宿舍复杂场景的边界失效规律与 HRI 四维用户体验尚未开展系统研究**", "决定中期/结题报告的学术深度：哪些反光/遮挡会导致拟合退化、哪些口语偏好需追问澄清、软包/异形件怎样建模最合用", "将释放出来的组员精力转向“人 + AI 协同研究”，聚焦真实误差归因分析与 HRI 四维用户盲测"],
        ],
        col_widths_cm=[1.0, 5.4, 5.2, 5.7],
        font_size=8.1,
    )

    # ==================== 五、下周精简研究型工作计划 ====================
    add_h1(doc, "五、下周工作计划（2026 年 12 月 14 日 — 12 月 20 日｜精简减负与研究聚焦版）")
    add_body(
        doc,
        "考虑到 12 月中下旬即将进入期末复习，且纯工程搭建与离线脚手架已全部提前完成，下周**明确砍掉低投入产出比的重复工作**（不再折腾远程 GPU HTTP 实时联调、不再从零重配 4090 D 本地 7B VLM 或补画公开集逐像素 GT 报表）。全组仅发布 **3 项真正需要线下动手或人机协同深度研究的精简任务**，每人控制在 4–6 小时内完成：",
    )
    add_table(
        doc,
        ["任务类别与牵头线", "具体任务内容（人机协同分工）", "交付物与验收节点"],
        [
            [
                "任务 1（纯线下物理）\n真实宿舍实拍与\n三臂标定物送打\n（统筹 + D 方向）",
                "1. **12/14 完成真实宿舍实拍 `scene_real_v1`**：选 1 个 35–50 cm 真实宿舍柜格，摆 4–5 件典型真物（含 1 件固定插排、1 件翻盖盒、1 件水杯/圆柱瓶、1 件平顶硬盒），地面/底板平铺 1 张标准 A4 纸，1× 主摄留 EXIF、上下留 15% 余量绕拍 8 张原图；用卷尺量好柜格内径与物品长宽高并填入 `docs/scene_real_v1_gt_template.json`；\n2. **并行不阻塞送打三臂件**：直接网单打印 3 件哑光 PLA，回件后描黑端面十字槽、借游标卡尺 3×3 复测（验 ≤0.3 mm），有余力时补拍 `scene_real_v2` 对照 Z 轴误差。",
                "12/14 发出无压缩 `scene_real_v1` 原图包与封存真值表；12/18 前完成打印件卡尺复测记录",
            ],
            [
                "任务 2（人 + AI 协同研究）\n真机闭环跑数与\n真实误差归因分析\n（A + B + 几何）",
                "1. **离线一键跑通真柜闭环**：用 `scene_real_v1` 原图在 4090 D 跑一次 `DA3-LARGE-1.1`（顺手留一版 `VGGT-1B` 对照）与 6 类词表分割掩码；5 件真物品属性直接复用已有 VLM 清洗脚本 5 分钟出结果；调用 `python -m mars_core.ingest_real_scene --save-db` 导入工作台，正式为视觉攻坚阶段收口；\n2. **重点做研究型误差归因（人机协同）**：不要只交一张平均误差表，逐件拆解真实宿舍环境里**木纹弱纹理、透明/反光瓶体、靠墙强遮挡、紧邻贴放物品**各自引入了多少毫米误差、哪一环是主因，并同 AI 一起提炼可复现的拍摄规避规则或滤波改进假设。",
                "12/18 前在 `mars-platform` 跑出真实宿舍 3D 场景、完整毫米误差表与 1 份《真实宿舍边界失效与误差归因分析》",
            ],
            [
                "任务 3（人 + AI 协同研究）\n真实收纳偏好收集与\nHRI 四维体验评测\n（统筹 + 规划/交互线）",
                "1. **收集真实口语偏好边界**：面向宿舍真实收纳场景（书柜、桌下格、杂物盒）收集 20–30 条自然口语要求，直接输入 `mars-platform` 规则引擎测试，系统梳理**哪些口语偏好可以直接结构化、哪些含歧义必须由系统反向追问澄清**；\n2. **立项书 HRI 四维小规模盲测研究**：拿 `balanced / compact / easy_access` 三套 CP-SAT 方案及 Running Buffers 搬移步骤，邀请组内/宿舍同学按立项书对标的 **空间实用性、习惯便利性、语义分组、常识适宜性** 四个维度打分并记录不合理案例（尤其关注软包/线材/异形件建模边界），作为寒假迭代与中期汇报核心依据。",
                "12/20 前产出 20+ 条真实偏好测试集、歧义追问分类表与 HRI 四维体验初测总结",
            ],
        ],
        col_widths_cm=[3.0, 9.8, 4.5],
        font_size=8.1,
    )

    OUT_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUT_DOCX)

    # Strict zero-unparsed markdown check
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

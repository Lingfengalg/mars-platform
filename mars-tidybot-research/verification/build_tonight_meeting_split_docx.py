"""
分别生成两份图文完整的组会 Word 文档（平实口吻，期中考试已结束）：
1. deliverables/MARS组会材料_负责人主持用（2026-12-02）.docx
2. deliverables/MARS组会材料_发给组员（2026-12-02）.docx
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
IMG_TMP_DIR = RESEARCH_ROOT / "verification" / "meeting_figs_20261202"

OUT_HOST_DOCX = RESEARCH_ROOT / "deliverables" / "MARS组会材料_负责人主持用（2026-12-02）.docx"
OUT_TEAM_DOCX = RESEARCH_ROOT / "deliverables" / "MARS组会材料_发给组员（2026-12-02）.docx"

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


def set_cell_margins(cell, top=80, bottom=80, left=110, right=110):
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


def new_doc() -> Document:
    doc = Document()
    for s in doc.sections:
        s.top_margin = Cm(1.8)
        s.bottom_margin = Cm(1.8)
        s.left_margin = Cm(2.0)
        s.right_margin = Cm(2.0)
    return doc


def add_banner(doc, title: str, subtitle: str, note: str, bg_hex: str = "1B365D"):
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    shade_cell(cell, bg_hex)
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
    r1 = p1.add_run(title)
    set_run_font(r1, size_pt=15.0, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))

    p2 = cell.add_paragraph()
    p2.paragraph_format.space_before = Pt(0)
    p2.paragraph_format.space_after = Pt(3)
    r2 = p2.add_run(subtitle)
    set_run_font(r2, size_pt=9.8, color=RGBColor(0xD9, 0xE6, 0xF5))

    p3 = cell.add_paragraph()
    p3.paragraph_format.space_before = Pt(2)
    p3.paragraph_format.space_after = Pt(0)
    r3 = p3.add_run(note)
    set_run_font(r3, size_pt=9.4, color=RGBColor(0xFD, 0xE6, 0x8A))

    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(4)


def add_h1(doc, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(13)
    p.paragraph_format.space_after = Pt(5)
    p.paragraph_format.keep_with_next = True
    pPr = p._p.get_or_add_pPr()
    pPr.append(parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="8" w:space="3" w:color="1B365D"/></w:pBdr>'))
    r = p.add_run(text)
    set_run_font(r, size_pt=12.5, bold=True, color=NAVY)


def add_h2(doc, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(9)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    set_run_font(r, size_pt=11, bold=True, color=SLATE)


def add_body(doc, text: str, size=10.0):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(1.5)
    p.paragraph_format.space_after = Pt(4.5)
    p.paragraph_format.line_spacing = 1.4
    add_rich(p, text, size=size)


def add_bullet(doc, text: str, size=9.8):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(1.5)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.line_spacing = 1.38
    p.paragraph_format.left_indent = Cm(0.65)
    p.paragraph_format.first_line_indent = Cm(-0.35)
    dot = p.add_run("• ")
    set_run_font(dot, size_pt=size, bold=True, color=SLATE)
    add_rich(p, text, size=size)


def add_box(doc, title: str, lines: list[str], bg="EEF4FB", border="2B547E", title_color=NAVY):
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    shade_cell(cell, bg)
    set_cell_margins(cell, top=100, bottom=100, left=160, right=140)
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
    add_rich(p0, f"**{title}**", size=10.0, color=title_color)
    for idx, ln in enumerate(lines):
        p = cell.add_paragraph()
        p.paragraph_format.space_before = Pt(1)
        p.paragraph_format.space_after = Pt(2 if idx < len(lines) - 1 else 0)
        p.paragraph_format.line_spacing = 1.38
        add_rich(p, ln, size=9.6, color=DARK)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(3)


def add_table(doc, headers: list[str], rows: list[list[str]], col_widths_cm: list[float] | None = None, font_size=8.8):
    tbl = doc.add_table(rows=len(rows) + 1, cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.style = "Table Grid"
    for c_idx, h in enumerate(headers):
        cell = tbl.rows[0].cells[c_idx]
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        shade_cell(cell, "1B365D")
        set_cell_margins(cell, top=70, bottom=70, left=80, right=80)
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
            set_cell_margins(cell, top=65, bottom=65, left=80, right=80)
            if col_widths_cm:
                cell.width = Cm(col_widths_cm[c_idx])
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(1)
            p.paragraph_format.line_spacing = 1.22
            add_rich(p, val, size=font_size, color=DARK)

    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(4)


def add_figure(doc, img_path: Path, caption: str, width_inches: float = 6.3):
    p_img = doc.add_paragraph()
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_img.paragraph_format.space_before = Pt(4)
    p_img.paragraph_format.space_after = Pt(3)
    p_img.paragraph_format.keep_with_next = True
    p_img.add_run().add_picture(str(img_path), width=Inches(width_inches))

    p_cap = doc.add_paragraph()
    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_cap.paragraph_format.space_before = Pt(0)
    p_cap.paragraph_format.space_after = Pt(7)
    r_cap = p_cap.add_run(caption)
    set_run_font(r_cap, size_pt=9.0, color=MUTED, italic=True)


def get_figures() -> dict[str, Path]:
    return {
        "4models": PROTO_ROOT / "role_a_recon" / "outputs" / "comparison_4models_8views.png",
        "pos_neg": IMG_TMP_DIR / "fig2_vggt_crosshair_vs_da3base_fail.png",
        "role_d": PROTO_ROOT / "role_d_scale_calib" / "docs" / "D_标定物方案草图与尺寸图.png",
        "3dma": IMG_TMP_DIR / "fig4_3d_model_anything_preview.png",
    }


# Shared content blocks (tables & figures)
BENCHMARK_HEADERS = [
    "模型", "张数", "耗时\n(缓存后)", "显存",
    "两张图点同一柜角\n误差(目标 < 1%)", "A4 比例\n误差",
    "A4 校准后柜宽\n(真值 880 mm)", "A4 校准后柜高\n(真值 710 mm)", "不放 A4 直接猜宽",
]
BENCHMARK_ROWS = [
    ["VGGT-1B (`crop`)", "4", "71.4s（首跑）", "5.7 GB", "1.04%", "1.60%", "857.8 (2.5%)", "692.8 (2.4%)", "无绝对尺度"],
    ["**VGGT-1B** (`crop`)", "**8**", "**14.9s**", "6.7 GB", "**0.43% (通过)**", "**0.54%**", "866.2 (1.6%)", "698.3 (1.6%)", "无绝对尺度"],
    ["MapAnything (`apache`)", "4", "159.1s（首跑）", "6.3 GB", "2.29%", "5.43%", "900.4 (2.3%)", "722.6 (1.8%)", "2318 (+163%)"],
    ["MapAnything (`apache`)", "8", "31.5s", "8.0 GB", "3.33%", "5.28%", "892.0 (1.4%)", "718.6 (1.2%)", "**2396 (+172%)**"],
    ["DA3-BASE (`Apache 2.0`)", "4", "25.7s（首跑）", "1.4 GB", "20.43%（重影）", "1.21%", "882.9 (0.3%)", "721.2 (1.6%)", "无绝对尺度"],
    ["DA3-BASE (`Apache 2.0`)", "8", "4.6s", "2.2 GB", "18.53%（重影）", "1.65%", "894.2 (1.6%)", "723.5 (1.9%)", "无绝对尺度"],
    ["DA3-LARGE-1.1", "4", "55.4s（首跑）", "3.0 GB", "2.16%", "0.96%", "**881.6 (0.2%)**", "**713.0 (0.4%)**", "无绝对尺度"],
    ["**DA3-LARGE-1.1**", "**8**", "**6.2s**", "**4.5 GB**", "2.35%", "**0.52%**", "**873.3 (0.8%)**", "**706.6 (0.5%)**", "无绝对尺度"],
]
BENCHMARK_WIDTHS = [3.2, 0.9, 1.8, 1.3, 2.1, 1.4, 2.1, 2.1, 2.1]

ROLE_D_HEADERS = ["方案", "样子和尺寸", "能不能查三个方向", "能不能自动找角点", "打印和卡尺测量", "建议"]
ROLE_D_ROWS = [
    ["基线 1：A4 纸 / 钢尺", "210×297 mm 平面", "只能查平面，查不了高度", "不行，得手动点", "零成本，但纸容易翘", "留着做对照"],
    ["基线 2：打印 ChArUco 板", "160×120 mm 贴硬纸板", "只能查平面，查不了高度", "很准（亚像素级）", "普通打印机几分钟就行", "3D 打印机排队时先顶上"],
    ["**方案 3：三臂不等长直角架**", "**X=120 / Y=95 / Z=75 mm**，端面贴激光打印黑白编码贴纸", "**可以**，三条边分开算比例", "可以（每个码有编号）", "平放打印不要支撑，平端面很好用卡尺量", "**主推（STL 已做好）**"],
    ["方案 4：三级阶梯块", "底 120×80，高 25/50/75 mm", "可以", "可以", "不要支撑，就是比方案 3 重一倍多", "备选（STL 已做好）"],
    ["方案 5：十二面体标定塔", "直径约 90 mm 多面体", "可以，各个角度都能看见", "可以", "悬垂多不好打，普通卡尺很难准确量斜边", "暂不考虑"],
]
ROLE_D_WIDTHS = [3.2, 3.8, 2.4, 2.3, 3.1, 2.2]

THREE_DMA_HEADERS = ["取舍", "具体做法", "对我们的实际用处"]
THREE_DMA_ROWS = [
    ["可以借鉴", "按原拍照机位重新渲染，跟真实照片对照着改", "后面我们把点云变成简洁的 Three.js 柜子模型后，可以把网页虚拟相机切回当初手机拍照的位置截图，跟真照片叠在一起看，层板高没画偏、盒子没算胖一眼就能发现。咱们的 DA3 和 VGGT 本来就能导出每张图的相机参数，正好能接上。"],
    ["可以借鉴", "只把扫描当参考，输出能修改的 Three.js 场景和多种视图", "不直接把乱糟糟的点云当最终展示；它的代码是 MIT 协议，查看器里的全景视图、线框检查模式和物品平铺清点视图（Knolling），后面做网页时都可以参考。"],
    ["可以借鉴", "把建模和核对步骤写成固定的提示词文档", "它在仓库里放了 `.agents/skills/scan-to-threejs/SKILL.md`，我们后面也可以把常见步骤写成固定说明，方便大家和 AI 按统一标准干活。"],
    ["不要照搬", "用 iPhone Pro 激光雷达和 Apple RoomPlan 采集", "安卓手机和非 Pro 苹果机都用不了，而且 RoomPlan 只识别大墙面和大桌子，测不准柜格里的小杯子和小盒子。咱们用普通手机拍照加标定物的路线不能换。"],
    ["不要照搬", "花精力抠精细的材质和展示效果", "它主要是为了展示好看，不管东西怎么摆、盖子能不能打开。咱们这几周还是先把视觉尺寸和识别做准。"],
]
THREE_DMA_WIDTHS = [2.2, 4.8, 10.0]

PLAN_HEADERS = ["方向", "下周三（12 月 9 日）前要交的东西", "再往后一周（12 月 16 日）衔接"]
PLAN_ROWS = [
    ["A：照片转点云", "拿到真实 `scene_v1` 原图后，在 4090 D 上跑通 VGGT-1B、DA3-LARGE-1.1（加测 `use_ray_pose=True`）和 MapAnything 的 4/6/8 张对比，交点云截图、逐图对应数据和柜角误差。", "拿含 3D 标定物的 `scene_v2` 导出标定物端点三维坐标给 D，正式定出主用重建模型。"],
    ["B：分割与标注", "整理 SAM 2 / SAM 3 / Grounded-SAM-2 等候选清单；在 `scene_v1` 里挑 3 件物品，在 2～3 张不同角度图上手动圈出准确轮廓（原图尺寸单通道 PNG，跨图同号）留着当标准答案。", "跑 2～3 种自动分割模型，跟人工轮廓比对算 IoU，统计粘连、漏薄边和串号；试把二维轮廓映射到点云统一编号。"],
    ["C：多模态与属性", "选 2～3 个模型（4090 D 本地跑的 Qwen3-VL / InternVL 加在线 API），写一下各自怎么处理图片；定好 JSON 格式（开盖方向、防倒置、异形物稳定姿态和照片依据）并跑通首次输出。", "同一批 3 件真物品（尽量带 1～2 件异形物）逐项判对错、数清楚每个模型编造了几次，并测连跑三次稳不稳定。"],
    ["D：尺度标定物", "看一下现成的三臂架和阶梯块 STL 文件有没有要改的地方；联系创客空间或实验室预约 3D 打印（排不上队先用普通打印机打一张 ChArUco 板贴硬纸板顶上）；配合 `scene_v1` 放 A4 纸或钢尺并量尺寸。", "用游标卡尺复测 3D 打印件，放进柜格拍 `scene_v2`，用脚本算毫米误差并和 A4 纸对比。"],
    ["统筹", "今晚收齐上周文件归档；建共用原图文件夹并组织拍完 `scene_v1` 发群；排好 4090 D 时段；单独收好卷尺真值；下周三汇总写第 2 周周报。", "组织拍 `scene_v2`、检查各方向输出格式能不能衔接上、推进最终定型。"],
]
PLAN_WIDTHS = [2.6, 7.6, 6.8]

SHOOT_RULES = [
    "1. 拍照时锁死 1× 主摄像头，关掉自动微距、广角切换、人像虚化和闪光灯，光线尽量均匀。",
    "2. 柜格上下各多留 10%～15% 的空白，不要贴着画面边缘拍（VGGT 默认会裁掉竖图上下各 12.5%）。",
    "3. 一共拍 6～8 张：正面左、中、右之外，再补一张略俯视（看到层板顶面）和一张略仰视，相邻照片重叠 60% 以上；里面摆 3～4 件真实日常物品，再平放一张 A4 纸或钢尺。",
    "4. 照片一定按原图传（网盘、数据线或微信勾原图），不要发微信压缩图。",
    "5. 用卷尺量出来的柜格内径和物品长宽高，先只私发给统筹收着，不发大群，免得后面算误差时提前泄题。",
]

ROLE_D_NOTES = [
    "耗材尽量选哑光灰或哑光白 PLA，不要用亮面或丝绸料，反光容易让点云出空洞。",
    "切片时选 0.20 mm 层高、4 圈外壁、25% 填充，不需要加支撑；模型底面已经自带 1 mm 倒角，能避免底层外扩影响量尺寸。可以一次打 2 个，放柜格前左和后右，顺便检查深处的尺寸有没有变形。",
    "黑白编码不要直接 3D 打印（太小容易糊），用普通激光打印机打在哑光不干胶纸上（20×20 mm 的 `4×4` 码加 2 mm 白边），平平贴在各臂端面就行。",
    "打完放凉后，一定要拿游标卡尺把每条边重新量一遍，后面算比例尺全用卡尺实测数，别直接用图纸上的理论值。",
]


def add_shared_results_section(doc: Document, figs: dict[str, Path], section_title: str, include_host_dir: bool):
    add_h1(doc, section_title)

    add_h2(doc, "1. 学校 RTX 4090 D 使用情况和 4 个点云模型测试")
    gpu_lines = [
        "在平台建容器时，选 **1 张整卡**就够了，不要选双卡。咱们跑这些模型的脚本默认只用一张卡，选两张不会变快，只会多扣机时。",
        (
            "账号的家目录 `/home/uSTUDENT_ID` 挂在持久化存储上，容器 3 小时到期重启后，放在家目录里的权重和代码不会丢。"
            if include_host_dir
            else "平台账号的家目录挂在持久化存储上，容器 3 小时到期重启后，放在家目录里的权重和代码不会丢。"
        ),
        "服务器能直接连 `hf-mirror.com`、`modelscope.cn` 和清华 pip 源，速度很快；只有 `github.com` 连不上，需要开源代码时在自己电脑下完压缩包传上去就行。",
    ]
    add_box(doc, "学校 GPU 平台使用说明", gpu_lines, bg="FFF8E7", border="D97706", title_color=WARN_TEXT)

    add_body(
        doc,
        "今天先拿一套 8 个角度的合成柜格图（640×480，地上放了一张标准 A4 纸 210×297 mm，柜格内宽 880 mm、前立面高 710 mm），在学校 RTX 4090 D 上跑通了 4 个模型（4 张图和 8 张图各跑了一轮，共 8 组）。算误差时，用 A4 纸算出来的比例尺去量柜子的宽和高，不拿同一条边自己验自己：",
    )
    add_table(doc, BENCHMARK_HEADERS, BENCHMARK_ROWS, col_widths_cm=BENCHMARK_WIDTHS, font_size=8.0)

    add_figure(
        doc,
        figs["4models"],
        "图 1：8 张合成柜格图在 4090 D 上跑出的正视点云（从左到右：真值 GT / VGGT-1B / MapAnything / DA3-LARGE-1.1）",
        width_inches=6.5,
    )
    add_figure(
        doc,
        figs["pos_neg"],
        "图 2：左两张是 VGGT-1B 在两张不同角度图上核对同一个柜角（误差 0.43%）；右图是小模型 DA3-BASE 右边柜壁出现重影（误差 18.5%，已淘汰）",
        width_inches=6.5,
    )
    add_body(
        doc,
        "这轮测试主要是先验证代码通不通、摸摸各个模型的底，**现在还没有最终定死用哪一个**。除了明显重影的 `DA3-BASE` 可以直接淘汰外，剩下三个各有长处：VGGT-1B（8 张）跨图柜角最稳（误差 0.43%）且有商用友好权重；DA3-LARGE-1.1 最快最省显存（6.2 秒 / 4.5 GB），用 A4 纸校准后量 880 mm 的柜子误差不到 7 毫米（0.5%～0.8%），后面还可以试试开它的高精度位姿开关 `use_ray_pose=True`（注意这个大权重是非商用的，课程和比赛能用）；MapAnything 协议最干净（代码和权重都是 Apache 2.0），但它不放参照物直接猜柜宽猜出了 2.39 米（偏了 172%），放了 A4 纸换算后误差才降回 1.2%～1.4%，这也说明物理标定物省不掉。最后选谁，等这周真手机照片拍出来再比一轮才能定。",
    )

    add_h2(doc, "2. 角色 D（3D 打印尺度标定物）：5 种方案对比和现成模型")
    add_body(
        doc,
        "上面几个重建模型内部把图片都缩到了 504～518 像素宽，拍一个 800～900 mm 的柜格时，点图里 1 个像素就差不多是 2 mm。标定物做得太小，点偏 1 像素误差就会被放大很多；A4 纸平放在地上查不出高度（Z 轴）有没有被压扁，而且容易翘边；普通正方体六个面一样，拍斜了或被挡住一半就分不清哪条边是哪条。对比了 5 种方案后，目前最推荐方案 3（不等长三臂直角标定架）：",
    )
    add_table(doc, ROLE_D_HEADERS, ROLE_D_ROWS, col_widths_cm=ROLE_D_WIDTHS, font_size=8.3)
    add_figure(
        doc,
        figs["role_d"],
        "图 3：标定物尺寸草图（左为主推的三臂不等长直角架 120×95×75 mm，右为备选的三级阶梯块）",
        width_inches=6.5,
    )
    add_box(doc, "打印和测量时注意几点", ROLE_D_NOTES, bg="ECFDF5", border="16A34A", title_color=GREEN_TEXT)

    add_h2(doc, "3. 新看到的开源项目参考：wesbos/3d-model-anything（MIT 协议）")
    add_body(
        doc,
        "最近有个约 2K Star 的开源项目 `3D Model Anything`，用带激光雷达的 iPhone 扫一圈房间，再交给 AI 写成能在浏览器里修改的 Three.js 场景。看了一下仓库代码，有几个思路后面用得上，但也有两块别被带偏：",
    )
    add_figure(
        doc,
        figs["3dma"],
        "图 4：wesbos/3d-model-anything（MIT 协议）页面演示效果，左为扫描建出的可改场景，右为网页多视角查看器",
        width_inches=6.0,
    )
    add_table(doc, THREE_DMA_HEADERS, THREE_DMA_ROWS, col_widths_cm=THREE_DMA_WIDTHS, font_size=8.6)


def build_host_doc(figs: dict[str, Path]):
    doc = new_doc()
    add_banner(
        doc,
        "MARS 组会材料（负责人主持用，2026 年 12 月 2 日晚）",
        "仅用于自己主持开会和投屏；发给同学请用另一份《MARS组会材料_发给组员（2026-12-02）.docx》",
        "第 1 周周报已交，五个开源项目上周三已收尾，期中考试也已结束；今晚主要整理上周视觉进展，把后面剩下的活定下来。",
    )

    add_h1(doc, "一、今晚开会怎么安排（大概 35 分钟）")
    add_table(
        doc,
        ["顺序", "大约时间", "聊什么", "开完要定下什么"],
        [
            ["1. 整理上周工作", "12 分钟", "A / B / C / D 轮流说一下上周视觉方向看了什么资料、跑没跑通、卡在哪里", "把上周各自零散干的活归拢清楚，会后传进共享文件夹"],
            ["2. 看今天跑的结果", "12 分钟", "投屏看学校 4090 D 跑出来的 4 个点云模型、标定物草图，顺便聊下新看到的 3D Model Anything", "大家知道学校显卡怎么选、标定物为什么必须做、哪些做法值得参考"],
            ["3. 定后面剩下的活", "11 分钟", "定下谁拍第一批真实柜格照片、排一下显卡和 3D 打印机时间、对清楚下周三（12/09）要交什么", "每人清楚接下来一周干什么，散会就能动手"],
        ],
        col_widths_cm=[3.2, 2.0, 6.8, 5.0],
    )

    add_h1(doc, "二、先整理上周的视觉工作")
    add_box(
        doc,
        "开场可以这么说",
        [
            "“大家晚上好，期中刚考完，咱们今晚开个短会，大概半个多小时，把节奏重新拉起来。先说一下，第 1 周周报已经交上去了，之前那五个开源项目上周三也都收完尾了，今晚不再回头讲它们，直接看视觉这一块。”",
            "“咱们先把上周（11 月 25 号到今天）各自在视觉任务上干的活理一遍。前阵子大家都在忙期中，没做完很正常，每人一两分钟说三件事就行：第一，上周看了哪几个工具或论文；第二，有没有试跑过，报错卡在哪；第三，手头的笔记、截图或者报错记录整理好了没，今晚散会统一传到共享文件夹里，后面写第 2 周周报直接用。”",
        ],
        bg="EEF4FB",
        border="2B547E",
    )

    add_h2(doc, "上周进展记录表（开会时顺手填）")
    add_table(
        doc,
        ["方向", "负责同学", "上周看了哪些方案或资料", "试跑情况和卡点", "会后要归档的文件"],
        [
            ["A：照片转点云", "（填名）", "查了 6 个开源重建方案，挑出 VGGT / DA3 / MapAnything", "今天已在学校 4090 D 跑通 4 个模型的合成图测试", "评估表、对比图、运行日志"],
            ["B：物品分割标注", "（填名）", "（现场记：SAM 2 / SAM 3 / Grounded-SAM-2 等）", "（现场记：标注工具装好没、3 件人工轮廓画了多少）", "（候选表、轮廓图）"],
            ["C：多模态与属性", "（填名）", "（现场记：Qwen3-VL / InternVL / 在线 API 等）", "（现场记：架构笔记、JSON 格式跑通没、接口报错）", "（模型表、原始输出）"],
            ["D：尺度标定物", "（填名）", "查了 5 种标定方案，目前主推三臂不等长 120×95×75 mm", "草图和 2 个可直接打印的 STL 模型已经做好", "草图、STL、验算脚本"],
        ],
        col_widths_cm=[3.0, 1.8, 4.5, 4.7, 3.0],
    )

    add_shared_results_section(doc, figs, "三、今天跑出来的几个结果（直接投屏给大家看）", include_host_dir=True)

    add_h1(doc, "四、接下来剩下的视觉工作怎么安排")
    add_body(
        doc,
        "期中已经考完，接下来两周时间更充裕，视觉部分分两步推进：下周三（**12 月 9 日**）前，先把第一批真实柜格照片（`scene_v1`）拍好，四个方向都在真图上跑通第一轮；再下一周（**12 月 16 日**），换上打印好的 3D 标定物重拍一批（`scene_v2`），把真机多方案对比和毫米误差全算出来，最后再定主用路线。",
    )
    add_table(doc, PLAN_HEADERS, PLAN_ROWS, col_widths_cm=PLAN_WIDTHS, font_size=8.4)
    add_box(doc, "拍第一批真实柜格照片（scene_v1）时的要求", SHOOT_RULES, bg="FEF2F2", border="DC2626", title_color=RED_TEXT)

    add_h2(doc, "今晚散会前需要定下来的几件事")
    for item in [
        "☐  A / B / C / D 上周的视觉进展已经过完，大家会后把零散文件传进共享文件夹",
        "☐  定好谁去拍第一批真实柜格原图 `scene_v1`（____），哪天发到群里（12 月 __ 日）",
        "☐  确认卷尺量出来的真值只私发给统筹保管",
        "☐  确认创客空间 / 实验室 3D 打印机排期（排不上就先打 ChArUco 纸板顶上）",
        "☐  排好大家用学校 4090 D 的时间，每人复述一遍下周三（12 月 9 日）要交什么",
    ]:
        add_bullet(doc, item, size=9.6)

    add_h1(doc, "五、相关文件和服务器地址速查（仅负责人留底）")
    add_table(
        doc,
        ["内容", "文件路径 / 地址", "说明"],
        [
            ["第 1 周周报（已提交）", "`mars-tidybot-research/deliverables/MARS项目周报_20261130-20261206.docx`", "存档留底"],
            ["视觉任务具体要求", "`mars-tidybot-research/deliverables/视觉攻坚任务具体要求（12月2日-12月9日）.docx`", "按 11/18 录音整理的细则"],
            ["角色 A 调研与实测报告", "`ai-storage-assistant/role_a_recon/docs/A_候选方案评估表与第1周调研报告.docx`", "6 个候选评估 + 4090 D 实测"],
            ["角色 A 对比图与日志", "`ai-storage-assistant/role_a_recon/outputs/comparison_4models_8views.png` 及 `logs/*.csv`", "四模型对比图与运行记录"],
            ["角色 D 调研与设计报告", "`ai-storage-assistant/role_d_scale_calib/docs/D_尺度标定物深度调研与最优方案设计.docx`", "5 种方案对比与打印参数"],
            ["角色 D 可打印模型", "`ai-storage-assistant/role_d_scale_calib/cad/MARS_TriScale_120x95x75.stl`（及 `SteppedBlock`）", "可直接切片 3D 打印"],
            ["角色 D 误差脚本", "`ai-storage-assistant/role_d_scale_calib/scripts/compute_scale_and_error.py`", "算三轴比例尺和验算误差"],
            ["学校 RTX 4090 D", "`uSTUDENT_ID@GPU_HOST`（密钥 `~/.ssh/mars_gpu_temp_ed25519`；NFS 目录 `/home/uSTUDENT_ID/`）", "4 个模型权重已缓存在 `~/.cache/huggingface`（容器 3 小时重开后端口会变）"],
        ],
        col_widths_cm=[3.2, 8.8, 5.0],
        font_size=8.2,
    )

    OUT_HOST_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUT_HOST_DOCX)
    return OUT_HOST_DOCX


def build_team_doc(figs: dict[str, Path]):
    doc = new_doc()
    add_banner(
        doc,
        "MARS 视觉阶段进展与接下来安排（2026 年 12 月 2 日）",
        "周三晚组会同步材料（发给各位同学阅读）",
        "第 1 周周报已交，五个开源项目上周三已收尾，期中考试也结束了；下面汇总了今天跑出的几项结果和后面两周各方向的安排。",
        bg_hex="24476B",
    )

    add_h1(doc, "一、上周视觉资料先统一归档")
    add_body(
        doc,
        "前阵子大家都在忙期中，上周（11 月 25 日到今天）在视觉方向上做的调研笔记、试跑截图、候选清单或报错记录可能比较散。今晚过完进度后，麻烦每位同学把自己手头的文件整理一下传进共享文件夹，下周汇总写第 2 周周报时可以直接用。",
    )

    add_shared_results_section(doc, figs, "二、今天同步的几项进展", include_host_dir=False)

    add_h1(doc, "三、接下来两周各方向的安排（12 月 9 日 & 12 月 16 日）")
    add_body(
        doc,
        "期中已经考完，接下来两周集中把视觉部分往前推：下周三（**12 月 9 日**）前先把第一批真实柜格照片（`scene_v1`）拍好，让四个方向都在真图上跑通第一轮；**12 月 16 日**前换上 3D 打印标定物重拍一批（`scene_v2`），算出真实毫米误差，再正式定下各方向主用方案。",
    )
    add_table(doc, PLAN_HEADERS, PLAN_ROWS, col_widths_cm=PLAN_WIDTHS, font_size=8.5)

    add_h1(doc, "四、拍共用照片的要求和几条注意事项")
    add_box(doc, "拍第一批真实柜格照片（scene_v1）时的要求", SHOOT_RULES, bg="FEF2F2", border="DC2626", title_color=RED_TEXT)

    add_h2(doc, "几条大家一起注意的事")
    add_bullet(doc, "每个方向至少实测对比 2～3 个方案，别只听 AI 推荐一个就直接定。")
    add_bullet(doc, "柜子和物品统一编号（`cabinet_01`、`item_01`），单位全用毫米，看不清或不知道的项就写 `unknown` 或 `null`，不编数字。")
    add_bullet(doc, "选了什么工具、改了什么输出格式当天在群里说一声，方便上下游对接口。")
    add_bullet(doc, "配环境或调代码超过 2 小时没进展就先停下来发群求助，或者切备选方案，把完整报错和排查过程留下来就行。")

    OUT_TEAM_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUT_TEAM_DOCX)
    return OUT_TEAM_DOCX


def verify_docx(path: Path):
    chk = Document(path)
    bad = []
    outdated = []
    forbidden_terms = ["复习期中", "考试周", "最近考试多", "一站式", "控场", "三大干货", "实测铁证", "双主力领跑"]

    def check_text(loc: str, txt: str):
        # Allow literal glob pattern logs/*.csv
        cleaned = txt.replace("logs/*.csv", "")
        if "*" in cleaned or "`" in cleaned or cleaned.startswith("#"):
            bad.append((loc, txt[:90]))
        for term in forbidden_terms:
            if term in txt:
                outdated.append((loc, term, txt[:80]))

    for i, p in enumerate(chk.paragraphs, 1):
        check_text(f"p{i}", p.text)
    for ti, t in enumerate(chk.tables, 1):
        for r in t.rows:
            for c in r.cells:
                check_text(f"t{ti}", c.text)

    print(
        f"{path.name}: {path.stat().st_size} bytes | "
        f"Paragraphs={len(chk.paragraphs)}, Tables={len(chk.tables)}, "
        f"Images={len(chk.inline_shapes)}, Unparsed={len(bad)}, Outdated={len(outdated)}"
    )
    for item in bad:
        print("  UNPARSED:", item)
    for item in outdated:
        print("  OUTDATED:", item)


def main():
    figs = get_figures()
    p_host = build_host_doc(figs)
    p_team = build_team_doc(figs)
    verify_docx(p_host)
    verify_docx(p_team)


if __name__ == "__main__":
    main()

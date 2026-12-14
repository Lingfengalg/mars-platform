"""
生成与 Markdown 交接手册完全一致的正式排版 Word 交接文档：
deliverables/MARS项目完整技术与工程交接文档（2026-12-14）.docx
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
OUT_DOCX = RESEARCH_ROOT / "deliverables" / "MARS项目完整技术与工程交接文档（2026-12-14）.docx"
EVIDENCE_SHOT_CPSAT = Path(__file__).resolve().parent / "local_only" / "cpsat.png"

NAVY = RGBColor(0x1B, 0x36, 0x5D)
SLATE = RGBColor(0x2B, 0x54, 0x7E)
DARK = RGBColor(0x1F, 0x29, 0x37)
MUTED = RGBColor(0x52, 0x60, 0x6D)
GREEN_TEXT = RGBColor(0x16, 0x65, 0x34)
WARN_TEXT = RGBColor(0x92, 0x40, 0x0E)


def set_run_font(run, font_name="微软雅黑", east_asia="微软雅黑", size_pt=9.6, bold=False, color=DARK, italic=False):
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


def add_rich(p, text: str, size=9.6, color=DARK, bold=False):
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
                    set_run_font(p.add_run(sub[1:-1]), "Consolas", "微软雅黑", max(8.2, size - 0.5), True, color)
                else:
                    set_run_font(p.add_run(sub), size_pt=size, bold=True, color=color)
        elif part.startswith("`") and part.endswith("`"):
            set_run_font(p.add_run(part[1:-1]), "Consolas", "微软雅黑", max(8.2, size - 0.5), bold, SLATE if not bold else color)
        else:
            set_run_font(p.add_run(part), size_pt=size, bold=bold, color=color)


def shade_cell(cell, hex_color: str):
    cell._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>'))


def set_cell_margins(cell, top=60, bottom=60, left=80, right=80):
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
    p1.paragraph_format.space_after = Pt(4)
    set_run_font(p1.add_run(title), size_pt=14.6, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))
    p2 = cell.add_paragraph()
    p2.paragraph_format.space_after = Pt(3)
    set_run_font(p2.add_run(subtitle), size_pt=9.4, color=RGBColor(0xD9, 0xE6, 0xF5))
    p3 = cell.add_paragraph()
    set_run_font(p3.add_run(note), size_pt=9.0, color=RGBColor(0xFD, 0xE6, 0x8A))
    doc.add_paragraph().paragraph_format.space_after = Pt(3)


def add_h1(doc, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(11.5)
    p.paragraph_format.space_after = Pt(4.5)
    p.paragraph_format.keep_with_next = True
    p._p.get_or_add_pPr().append(
        parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="8" w:space="3" w:color="1B365D"/></w:pBdr>')
    )
    set_run_font(p.add_run(text), size_pt=12.0, bold=True, color=NAVY)


def add_h2(doc, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    set_run_font(p.add_run(text), size_pt=10.6, bold=True, color=SLATE)


def add_body(doc, text: str, size=9.5):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(1.5)
    p.paragraph_format.space_after = Pt(3.8)
    p.paragraph_format.line_spacing = 1.38
    add_rich(p, text, size=size)


def add_bullet(doc, text: str, size=9.3):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(1.2)
    p.paragraph_format.space_after = Pt(2.4)
    p.paragraph_format.line_spacing = 1.35
    p.paragraph_format.left_indent = Cm(0.58)
    p.paragraph_format.first_line_indent = Cm(-0.32)
    set_run_font(p.add_run("• "), size_pt=size, bold=True, color=SLATE)
    add_rich(p, text, size=size)


def add_code_box(doc, title: str, code_lines: list[str]):
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    shade_cell(cell, "F3F6FA")
    set_cell_margins(cell, top=75, bottom=75, left=125, right=110)
    cell._tc.get_or_add_tcPr().append(
        parse_xml(
            f'<w:tcBorders {nsdecls("w")}>'
            f'<w:top w:val="single" w:sz="4" w:color="DCE2E9"/>'
            f'<w:right w:val="single" w:sz="4" w:color="DCE2E9"/>'
            f'<w:bottom w:val="single" w:sz="4" w:color="DCE2E9"/>'
            f'<w:left w:val="single" w:sz="18" w:color="1B365D"/>'
            f'</w:tcBorders>'
        )
    )
    p0 = cell.paragraphs[0]
    p0.paragraph_format.space_after = Pt(3)
    set_run_font(p0.add_run(title), size_pt=9.2, bold=True, color=NAVY)
    for idx, ln in enumerate(code_lines):
        p = cell.add_paragraph()
        p.paragraph_format.space_before = Pt(0.5)
        p.paragraph_format.space_after = Pt(1 if idx < len(code_lines) - 1 else 0)
        p.paragraph_format.line_spacing = 1.22
        set_run_font(p.add_run(ln), font_name="Consolas", east_asia="微软雅黑", size_pt=8.4, color=DARK)
    doc.add_paragraph().paragraph_format.space_after = Pt(3)


def add_box(doc, title: str, lines: list[str], bg="ECFDF5", border="16A34A", title_color=GREEN_TEXT):
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    shade_cell(cell, bg)
    set_cell_margins(cell, top=80, bottom=80, left=140, right=120)
    cell._tc.get_or_add_tcPr().append(
        parse_xml(
            f'<w:tcBorders {nsdecls("w")}>'
            f'<w:top w:val="none"/><w:right w:val="none"/><w:bottom w:val="none"/>'
            f'<w:left w:val="single" w:sz="20" w:color="{border}"/>'
            f'</w:tcBorders>'
        )
    )
    p0 = cell.paragraphs[0]
    p0.paragraph_format.space_after = Pt(3)
    add_rich(p0, f"**{title}**", size=9.5, color=title_color)
    for idx, ln in enumerate(lines):
        p = cell.add_paragraph()
        p.paragraph_format.space_after = Pt(2 if idx < len(lines) - 1 else 0)
        p.paragraph_format.line_spacing = 1.34
        add_rich(p, ln, size=9.0, color=DARK)
    doc.add_paragraph().paragraph_format.space_after = Pt(3)


def add_table(doc, headers: list[str], rows: list[list[str]], col_widths_cm: list[float] | None = None, font_size=8.0):
    tbl = doc.add_table(rows=len(rows) + 1, cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.style = "Table Grid"
    for c_idx, h in enumerate(headers):
        cell = tbl.rows[0].cells[c_idx]
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        shade_cell(cell, "1B365D")
        set_cell_margins(cell, top=54, bottom=54, left=65, right=65)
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
            set_cell_margins(cell, top=50, bottom=50, left=65, right=65)
            if col_widths_cm:
                cell.width = Cm(col_widths_cm[c_idx])
            p = cell.paragraphs[0]
            p.paragraph_format.line_spacing = 1.2
            add_rich(p, val, size=font_size, color=DARK)
    doc.add_paragraph().paragraph_format.space_after = Pt(4)


def main():
    doc = Document()
    for s in doc.sections:
        s.top_margin = Cm(1.7)
        s.bottom_margin = Cm(1.7)
        s.left_margin = Cm(1.85)
        s.right_margin = Cm(1.85)
        p = s.footer.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        set_run_font(p.add_run("MARS 项目完整技术与工程交接文档（2026-12-14）"), size_pt=8.0, color=MUTED)

    add_banner(
        doc,
        "MARS 项目完整技术与工程交接文档（2026-12-14）",
        "项目：MARS 多模态感知与三维重建智能收纳系统（北邮 2026 级雏雁计划，2026-11 至 2027-04）",
        "指导教师：鲁鹏 副教授  |  团队：贺虹博、杨士杰、杜晟铭、耿東轩、郭瑞鑫  |  适用：团队移交 & 新 AI 对话窗口零断层接手",
    )

    # 一、项目状态快照
    add_h1(doc, "一、项目当前总进度快照（截至 2026-12-14）")
    add_bullet(doc, "**上游视觉选型全面定型**：已完成本地 RTX 5060 真柜对比、校内 4090 D 合成基准与 Google Colab（T4/L4）三大公开真实集横评，全链路模型与算法已锁死。")
    add_bullet(doc, "**跨模块 5 项严重衔接缺陷已全部排雷**：31° 俯仰倾斜坐标冲突、单位猜测静默错标、2D 掩码边缘飞桥、向量化去噪提速 6.6–15.8× 与外包板厚误差均已在代码侧修复并验证。")
    add_bullet(doc, "**基础应用框架 `mars-platform` v0.3 已建成验收**：含 `OR-Tools CP-SAT` 精确三维求解器（27.9–31.4 ms 最优解）、固定插排锁位、`Running Buffers` 临时缓冲区搬移序列、中文自然语言偏好规则（`LLM_DRAFT` → `USER_CONFIRMED`）、离线真柜一键导入 CLI、SQLite 可撤回台账及本地 Three.js 工作台。")
    add_bullet(doc, "**测试与服务现状**：2026-12-14 复核 `pytest` **10/10 全部通过（4.79 s）**；桌面（1440×900）与移动（390×844）实机浏览器验收 0 报错、0 溢出。因服务端重启，原后台 `uvicorn` 已停止，按第五章命令即可重新拉起 `http://127.0.0.1:8088`。")

    if EVIDENCE_SHOT_CPSAT.exists():
        p_img = doc.add_paragraph()
        p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_img.paragraph_format.space_before = Pt(3)
        p_img.paragraph_format.space_after = Pt(2)
        p_img.paragraph_format.keep_with_next = True
        p_img.add_run().add_picture(str(EVIDENCE_SHOT_CPSAT), width=Inches(6.2))
        p_cap = doc.add_paragraph()
        p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_cap.paragraph_format.space_after = Pt(5)
        set_run_font(
            p_cap.add_run("图 1：当前已验收的 mars-platform v0.3 实机运行界面（OR-Tools CP-SAT 最优解 + 固定插排锁位 + 自然语言规则联动 120 mm 开盖净空）"),
            size_pt=8.5,
            color=MUTED,
            italic=True,
        )

    # 二、已锁定架构与 6 条铁律
    add_h1(doc, "二、已锁定全链路架构与 6 条工程铁律（严禁回退）")
    add_table(
        doc,
        ["模块", "主用锁定方案", "备选 / 淘汰路线", "关键实测证据"],
        [
            ["方向 A：点云重建", "**`DA3-LARGE-1.1 (use_ray_pose=True)`**", "商用备选 **`VGGT-1B`**；淘汰 `MapAnything` / `DA3-BASE`", "MultiScan 三组真实柜体全第一（F50 67.4%–69.0%，大跨度 ATE 123.5 mm 胜 VGGT 903.7 & Giant 743.5）；MapAnything 货架裸尺度偏 **+166%–+585%**"],
            ["方向 B：分割同号", "**`GroundingDINO + SAM 2.1`**（6 类词表 `thr=0.25`）+ **3D 投射同号**", "FastSAM 仅作快览；淘汰 2D 邻帧 IoU 追踪", "BOP-HOPE **F1 84.5% / mIoU 0.907**；BOP-RU-APC 6 真实货架跨视角同号 **3D 100.0%（0/39 串号）** vs 2D 15.4%（33 串号）"],
            ["方向 D：尺度标定", "**三臂不等长 3D 标定物（120×90×60 mm）**", "首拍真柜临时用 **A4 纸 2D 基线**先行闭环", "STL 332 面水密校验通过；严格分离标定边与验算边；内置三轴 >2.5%/10% 各向异性告警"],
            ["几何：L2 + L2.5", "**三阶段去飞点** + **L2.5 柜体参数化** + **向量化 L2 OBB**", "明确不做研究级 L4 参数化特征树", "去天空飞点 **96.2%–99.9%**；自动纠 31° 倾斜后 4090 D 内径误差 **<0.7%**；去噪提速 **6.6–15.8×**；支持圆柱背面称补全"],
            ["方向 C：多模态属性", "**`Qwen2.5-VL-7B-Instruct`（或 Qwen3-VL）** + **3×投票 + P1.1 硬规则后处理**", "严禁单次裸输出直喂规划器", "Colab L4 原生 BF16 显存 15.66 GB / 19.34 s / 100% JSON 解析，拦截全部两类固定违规并平抑 25% 翻转率"],
            ["下游规划与工作台", "**`OR-Tools CP-SAT`（5 mm 网格）** + **固定件锁位** + **Running Buffers** + **草稿→确认规则**", "离线批跑一键导入优先，暂不做远程 GPU HTTP 穿透", "最优解耗时 **27.9–31.4 ms**、碰撞 **0 处**、缓冲区峰值 1 件；本地 Three.js 0.187.0 零外链"],
        ],
        col_widths_cm=[2.6, 4.4, 3.8, 6.5],
        font_size=7.9,
    )

    add_box(
        doc,
        "后续开发必须严守的 6 条防踩坑铁律",
        [
            "1. **严禁自动猜单位**：禁止 `diag < 10 -> ×1000` 启发式，跨模块强制显式传 `scale_mm_per_unit` 与 `units=\"mm\"`。",
            "2. **先 L2.5 纠偏再 L2 拟合**：Role A 为 OpenCV 相机0 系（倾角可达 31°），必须先转规范柜体右手系（X 右宽 / Y 内深 / Z 上高，原点=底层前左底角）。",
            "3. **2D 掩码投射 3D 必做内缩与跳变裁剪**：通过 `pixel_to_3d_map.py` 做 `erode_px=1..2` + 置信度下分位 + 2D 深度跳变过滤 + 边界钳位。",
            "4. **单侧缺背面必挂告警**：圆柱缺背面按可见直径对称补全；长方体/异形件靠斜拍多视角或草稿箱人工核对。",
            "5. **VLM 输出必过 `stage_c_vlm.py`**：强制纠正推断字段来源、补全缺失 `unknown_reason` 并做 3 次多数投票。",
            "6. **双源隔离与台账可撤回**：自然语言规则先入 `LLM_DRAFT`，人工点确认变 `USER_CONFIRMED` 后才驱动 CP-SAT；台账全记录支持一键撤回。",
        ],
        bg="FEF3C7",
        border="D97706",
        title_color=WARN_TEXT,
    )

    # 三、本地资产地图
    add_h1(doc, "三、本地文件与环境全景地图（精确路径）")
    add_table(
        doc,
        ["类别与根路径", "核心文件 / 子目录", "职责与注意事项"],
        [
            [
                "主应用工程（强烈推荐设为工作区）\n`C:\\Users\\MARS_USER\\.gemini\\antigravity\\scratch\\mars-platform\\`",
                "`mars_core/`（10 模块：schemas / stage_a~d / geom / rules / planner / pipeline / ingest_real_scene）\n`backend/{main.py, storage.py}`\n`frontend/{index.html, app.js, styles.css, vendor/three/}`\n`docs/scene_real_v1_gt_template.json`\n`tests/test_mars_platform.py`",
                "独立虚拟环境 `.venv\\Scripts\\python.exe`（Python 3.14.7 + FastAPI + OR-Tools 9.15.6755 + OpenCV + NumPy）；`data/mars_ledger.sqlite` 预置 3 场景；10/10 测试通过",
            ],
            [
                "跨模块联调与 4090 D 真实数据仓\n`C:\\Users\\MARS_USER\\.gemini\\antigravity\\scratch\\ai-storage-assistant\\`",
                "`role_a_recon/outputs/{A_run_08_da3large_syn8, A_run_02_vggt_syn8}`\n`role_a_recon/data/dev_synthetic_cabinet/00_raw_images/img_001.jpg`\n`integration_lab/{pixel_to_3d_map.py, l25_cabinet_fit.py, test_e2e_local_bridge.py}`\n`integration_lab/colab_suite/`（4 压测脚本）\n`integration_lab/mars_cad_c_delivery/`（L2 与 C 移交包）",
                "`mars-platform` 运行时直接调用 `integration_lab` 与 4090 D 点云包；注意 `transform_points_to_cabinet_mm` 对已缩放 mm 点云需传 `scale_mm=1.0`",
            ],
            [
                "调研、周报与文档交付仓\n`C:\\Users\\MARS_USER\\.gemini\\antigravity\\scratch\\mars-tidybot-research\\`",
                "`deliverables/`（历次周报、排雷报告、组会材料、立项书对齐方案）\n`verification/build_week2_report_v2_docx.py`（终版周报生成脚本）",
                "运行 Word / Pillow 生成脚本请用 `C:\\Users\\MARS_USER\\AppData\\Local\\Python\\bin\\python3.14.exe`（切勿使用系统商店空壳 `python`）",
            ],
        ],
        col_widths_cm=[4.8, 6.8, 5.7],
        font_size=7.9,
    )

    # 四、一键命令与 API 速查
    add_h1(doc, "四、常用命令与 REST 接口速查")
    add_code_box(
        doc,
        "PowerShell 一键常用命令（直接复制执行）",
        [
            "# 1. 启动本地三维工作台（浏览器访问 http://127.0.0.1:8088）",
            'Set-Location "C:\\Users\\MARS_USER\\.gemini\\antigravity\\scratch\\mars-platform"',
            ".\\.venv\\Scripts\\uvicorn.exe backend.main:app --host 127.0.0.1 --port 8088",
            "",
            "# 2. 运行全部 10 项单元与真实 4090 D 端到端集成测试",
            ".\\.venv\\Scripts\\pytest.exe -v",
            "",
            "# 3. 拍完真实宿舍 scene_real_v1 后离线一键导入工作台并生成毫米误差报告",
            '.\\.venv\\Scripts\\python.exe -m mars_core.ingest_real_scene --scene-id scene_real_v1 --title "真实宿舍柜格实测" --gt-json docs\\scene_real_v1_gt_template.json --run-dir "C:\\path\\to\\A_run_real_da3large" --report-out data\\scene_real_v1_error_report.json --save-db',
            "",
            "# 4. 一键重生成第 2 周终版图文 Word 周报",
            'C:\\Users\\MARS_USER\\AppData\\Local\\Python\\bin\\python3.14.exe "C:\\Users\\MARS_USER\\.gemini\\antigravity\\scratch\\mars-tidybot-research\\verification\\build_week2_report_v2_docx.py"',
        ],
    )

    add_body(
        doc,
        "**核心 API 速查（单端口 8088，Three.js 映射 `X_3=x/1000, Y_3=z/1000, Z_3=-y/1000`）**：`GET /api/health`、`GET /api/scenes`、`GET /api/scenes/{id}`、`POST /api/scenes/{id}/rerun-pipeline`、`POST /api/scenes/{id}/plan`、`POST /api/scenes/{id}/rules/parse`、`POST /api/scenes/{id}/rules/{rid}/confirm`、`DELETE /api/scenes/{id}/rules/{rid}`、`PATCH /api/scenes/{id}/items/{iid}`、`POST /api/scenes/{id}/items/{iid}/inventory`、`GET /api/scenes/{id}/ledger`、`POST /api/scenes/{id}/ledger/undo`、`POST /api/scenes/upload-photos`、`GET/POST /api/gpu/config`。",
    )

    # 五、下周仅剩的 3 项精简研究型任务
    add_h1(doc, "五、剩余真实缺口与下周 3 项精简任务（12/14 — 12/20）")
    add_body(
        doc,
        "因工程底座已全部抢先收口且临近期末复习，已主动砍掉远程 GPU HTTP 实时穿透、4090 D 本地 7B 从零重配及手绘公开集 GT 等低性价比事项。下周全组每人控制在 4–6 小时，仅聚焦以下 3 项真正需要线下实拍或人机协同研究的任务：",
    )
    add_table(
        doc,
        ["任务与牵头线", "执行要点与硬规范", "交付物与节点"],
        [
            [
                "任务 1（纯线下物理）\n宿舍实拍 `scene_real_v1`\n与三臂件并行送打\n（统筹 + D）",
                "1. 选 35–50 cm 宿舍真柜，摆 4–5 件真物（必含固定插排、翻盖盒、圆柱杯、平顶硬盒）+ 铺平 1 张 A4 白纸；1× 主摄留 EXIF、上下留 ≥15% 余量绕拍 8 张无压缩原图（严禁微信压缩）；卷尺实测填入 `docs/scene_real_v1_gt_template.json`；\n2. 并行网单打印 3 件 `120×90×60` 哑光 PLA（不阻塞主线），回件描黑十字槽并用游标卡尺 3×3 复测（验 ≤0.3 mm）。",
                "12/14 交无压缩原图包与封存真值 JSON；12/18 前交打印件卡尺复测表",
            ],
            [
                "任务 2（人机协同研究）\n真机闭环跑数与\n真实误差归因分析\n（A + B + 几何）",
                "1. 离线在 4090 D 用 `scene_real_v1` 跑通 `DA3-LARGE-1.1`（留一版 VGGT 对照）与 6 类分割掩码，5 件真物属性复用脚本 5 分钟出结果，跑 `ingest_real_scene.py --save-db` 导入工作台，为视觉攻坚正式关门；\n2. 重点拆解真实宿舍的**木纹弱纹理、透明反光、靠墙强遮挡、紧邻贴放**各自引入的毫米误差与失效边界。",
                "12/18 前交工作台真柜 3D 场景、毫米误差表与《真实宿舍误差归因分析》",
            ],
            [
                "任务 3（人机协同研究）\n口语偏好边界与\nHRI 四维体验盲测\n（统筹 + 规划/交互）",
                "1. 收集 20–30 条宿舍真实口语收纳需求测规则引擎，界定哪些含歧义需求必须由系统反向追问澄清；\n2. 按立项书 HRI 2026 四维指标（空间实用性、习惯便利性、语义分组、常识适宜性）对三套 CP-SAT 方案与 Running Buffers 搬移步骤做小规模盲测，总结软包/线材/异形件建模边界。",
                "12/20 前交 20+ 条偏好测试集、歧义追问分类表与 HRI 四维初测总结",
            ],
        ],
        col_widths_cm=[3.2, 9.6, 4.5],
        font_size=8.0,
    )
    add_body(
        doc,
        "注：如 Colab 面板上仍有空转的 A100 / L4 / T4 实例，在 `scene_real_v1` 真实宿舍照片拍好前建议先全部关机节省 CU。",
        size=9.1,
    )

    # 六、给新 AI 窗口的冷启动指令
    add_h1(doc, "六、给新 AI 对话窗口的 60 秒冷启动指令")
    add_code_box(
        doc,
        "可直接复制以下提示词发给新开对话，秒级接手不丢上下文",
        [
            "请接手 MARS（多模态感知与三维重建智能收纳系统，北邮雏雁计划）项目。",
            "1. 请先完整阅读交接文档：",
            "   C:\\Users\\MARS_USER\\.gemini\\antigravity\\scratch\\mars-platform\\docs\\MARS项目完整技术与工程交接文档（2026-12-14）.md",
            "2. 当前主应用目录为 C:\\Users\\MARS_USER\\.gemini\\antigravity\\scratch\\mars-platform\\",
            "   （独立环境 .venv\\Scripts\\python.exe，目前 pytest 10/10 全通过；可用 uvicorn backend.main:app --host 127.0.0.1 --port 8088 启动）。",
            "3. 严守交接文档第二章 6 条跨模块铁律（DA3-LARGE-1.1 主用、禁猜单位、先 L2.5 再 L2、3D 同号、VLM 3×投票+P1.1、规则草稿→确认）。",
            "4. 本次新对话我们要推进的具体任务是：【填写下一步，如：导入 scene_real_v1 真实宿舍实拍并分析误差归因】。",
        ],
    )

    OUT_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUT_DOCX)

    chk = Document(OUT_DOCX)
    bad = []
    for i, p in enumerate(chk.paragraphs, 1):
        if "*" in p.text or "`" in p.text or p.text.startswith("#"):
            bad.append((f"p{i}", p.text[:90]))
    for ti, t in enumerate(chk.tables, 1):
        for r in t.rows:
            for c in r.cells:
                # Ignore PowerShell comment lines starting with # inside code boxes
                if "*" in c.text or "`" in c.text:
                    bad.append((f"t{ti}", c.text[:90]))
    print(f"Saved: {OUT_DOCX} ({OUT_DOCX.stat().st_size} bytes)")
    print(f"Paragraphs={len(chk.paragraphs)}, Tables={len(chk.tables)}, Images={len(chk.inline_shapes)}, Unparsed={len(bad)}")
    for b in bad:
        print("  UNPARSED:", b)


if __name__ == "__main__":
    main()

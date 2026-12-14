"""
将 deliverables/MARS项目周报_20261130-20261206.md 转换为排版整洁的 Word 文档：
deliverables/MARS项目周报_20261130-20261206.docx
"""

import re
import sys
from pathlib import Path
from docx import Document
from docx.shared import Pt, RGBColor, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn, nsdecls

ROOT = Path(__file__).resolve().parent.parent
MD_PATH = ROOT / "deliverables" / "MARS项目周报_20261130-20261206.md"
OUT_PATH = ROOT / "deliverables" / "MARS项目周报_20261130-20261206.docx"

NAVY = RGBColor(0x1B, 0x36, 0x5D)
SLATE = RGBColor(0x2B, 0x54, 0x7E)
DARK_TEXT = RGBColor(0x1F, 0x29, 0x37)
MUTED_TEXT = RGBColor(0x55, 0x55, 0x55)


def set_run_font(run, font_name="微软雅黑", east_asia="微软雅黑", size_pt=10.5, bold=False, color=DARK_TEXT):
    run.font.name = font_name
    run.font.size = Pt(size_pt)
    run.bold = bold
    if color is not None:
        run.font.color.rgb = color
    rPr = run._r.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:eastAsia"), east_asia)


def add_rich_runs(p, text: str, base_size=10.5, base_color=DARK_TEXT, base_bold=False):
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
                    r = p.add_run(sub[1:-1])
                    set_run_font(r, font_name="Consolas", east_asia="微软雅黑", size_pt=max(9.0, base_size - 0.5), bold=True, color=base_color)
                else:
                    r = p.add_run(sub)
                    set_run_font(r, size_pt=base_size, bold=True, color=base_color)
        elif part.startswith("`") and part.endswith("`"):
            r = p.add_run(part[1:-1])
            set_run_font(r, font_name="Consolas", east_asia="微软雅黑", size_pt=max(9.5, base_size - 0.5), bold=base_bold, color=SLATE)
        else:
            r = p.add_run(part)
            set_run_font(r, size_pt=base_size, bold=base_bold, color=base_color)


def add_h1(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(14)
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.keep_with_next = True
    pPr = p._p.get_or_add_pPr()
    pBdr = parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="6" w:space="3" w:color="CBD5E1"/></w:pBdr>')
    pPr.append(pBdr)
    r = p.add_run(text)
    set_run_font(r, size_pt=13, bold=True, color=NAVY)


def add_h2(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    set_run_font(r, size_pt=11.5, bold=True, color=SLATE)


def add_body(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(5)
    p.paragraph_format.line_spacing = 1.4
    p.paragraph_format.first_line_indent = Cm(0.74)
    add_rich_runs(p, text, base_size=10.5)


def add_bullet(doc, text, level=0):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.line_spacing = 1.4
    p.paragraph_format.left_indent = Cm(0.75 + level * 0.65)
    p.paragraph_format.first_line_indent = Cm(-0.4)
    dot = p.add_run("◦  " if level > 0 else "•  ")
    set_run_font(dot, size_pt=10.5, bold=True, color=SLATE)
    add_rich_runs(p, text, base_size=10.5)


def add_numbered(doc, num_prefix: str, text: str, level=0):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.line_spacing = 1.4
    p.paragraph_format.left_indent = Cm(0.75 + level * 0.65)
    p.paragraph_format.first_line_indent = Cm(-0.55)
    num_run = p.add_run(f"{num_prefix} ")
    set_run_font(num_run, size_pt=10.5, bold=True, color=NAVY)
    add_rich_runs(p, text, base_size=10.5)


def add_md_table(doc, rows: list[list[str]]):
    if not rows:
        return
    ncols = len(rows[0])
    table = doc.add_table(rows=len(rows), cols=ncols)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.style = "Table Grid"
    for r_idx, row_vals in enumerate(rows):
        row = table.rows[r_idx]
        for c_idx in range(ncols):
            cell = row.cells[c_idx]
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            text = row_vals[c_idx] if c_idx < len(row_vals) else ""
            text = text.replace("<br>", "\n")
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.2
            if r_idx == 0:
                shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="1B365D"/>')
                cell._tc.get_or_add_tcPr().append(shading)
                add_rich_runs(p, text, base_size=8.5, base_color=RGBColor(0xFF, 0xFF, 0xFF), base_bold=True)
            else:
                if r_idx % 2 == 0:
                    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="F4F7FA"/>')
                    cell._tc.get_or_add_tcPr().append(shading)
                add_rich_runs(p, text, base_size=8.5, base_color=DARK_TEXT)
    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_before = Pt(0)
    spacer.paragraph_format.space_after = Pt(4)


def main():
    md_path = Path(sys.argv[1]) if len(sys.argv) > 1 else MD_PATH
    out_path = Path(sys.argv[2]) if len(sys.argv) > 2 else md_path.with_suffix(".docx")
    subtitle_text = sys.argv[3] if len(sys.argv) > 3 else "项目名称：MARS（多模态感知与三维重建智能收纳系统）"

    lines = md_path.read_text(encoding="utf-8").splitlines()
    doc = Document()

    for section in doc.sections:
        section.top_margin = Cm(2.0)
        section.bottom_margin = Cm(2.0)
        section.left_margin = Cm(2.0)
        section.right_margin = Cm(2.0)

    i = 0
    while i < len(lines):
        raw_line = lines[i]
        line = raw_line.strip()
        i += 1
        if not line or line == "---":
            continue
        if line.startswith("|") and line.endswith("|"):
            tbl_lines = [line]
            while i < len(lines) and lines[i].strip().startswith("|") and lines[i].strip().endswith("|"):
                tbl_lines.append(lines[i].strip())
                i += 1
            parsed = []
            for tl in tbl_lines:
                cells = [c.strip() for c in tl.strip("|").split("|")]
                if all(re.match(r"^:?-{2,}:?$", c) for c in cells if c):
                    continue
                parsed.append(cells)
            add_md_table(doc, parsed)
            continue
        if line.startswith("> "):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(6)
            p.paragraph_format.line_spacing = 1.35
            add_rich_runs(p, line[2:].strip(), base_size=10, base_color=MUTED_TEXT)
        elif line.startswith("# "):
            title = line[2:].strip()
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(6)
            r = p.add_run(title)
            set_run_font(r, size_pt=16, bold=True, color=NAVY)

            sub = doc.add_paragraph()
            sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
            sub.paragraph_format.space_before = Pt(0)
            sub.paragraph_format.space_after = Pt(12)
            sr = sub.add_run(subtitle_text)
            set_run_font(sr, size_pt=10, color=MUTED_TEXT)
        elif line.startswith("## "):
            add_h1(doc, line[3:].strip())
        elif line.startswith("### "):
            add_h2(doc, line[4:].strip())
        elif line.startswith("#### "):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(7)
            p.paragraph_format.space_after = Pt(3)
            p.paragraph_format.keep_with_next = True
            add_rich_runs(p, line[5:].strip(), base_size=10.5, base_color=NAVY, base_bold=True)
        elif line.startswith("* ") or line.startswith("- "):
            indent_level = 1 if (len(raw_line) - len(raw_line.lstrip(" "))) >= 2 else 0
            add_bullet(doc, line[2:].strip(), level=indent_level)
        elif re.match(r"^\d+\.\s+", line):
            indent_level = 1 if (len(raw_line) - len(raw_line.lstrip(" "))) >= 2 else 0
            m = re.match(r"^(\d+\.)\s+(.*)$", line)
            add_numbered(doc, m.group(1), m.group(2), level=indent_level)
        else:
            add_body(doc, line)

    doc.save(out_path)

    # 简单验收检查：确认无残留 Markdown 标记
    check_doc = Document(out_path)
    bad = []
    for idx, p in enumerate(check_doc.paragraphs, 1):
        t = p.text
        if "**" in t or "`" in t or t.startswith("#"):
            bad.append((idx, t))
    print(f"Saved: {out_path} ({out_path.stat().st_size} bytes)")
    print(f"Paragraph count: {len(check_doc.paragraphs)}, unparsed markdown markers: {len(bad)}")
    if bad:
        for item in bad:
            print("UNPARSED:", item)


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""
生成 C 方向的两张表：人工真值表 + 判对错表。
运行：python make_score_sheet.py
产出：score_sheet.xlsx（两个工作表，带下拉选项）
需要：pip install openpyxl
"""

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.utils import get_column_letter

# ============ 改成你自己的 ============
ITEMS = ["item_01", "item_02", "item_03"]
MODELS = ["qwen3-vl-plus", "glm-4.5v", "doubao-seed-1.6-vision"]
PROMPTS = ["P1"]
# =====================================

FIELDS = [
    ("name", "名称"),
    ("category", "类别"),
    ("shape", "形状"),
    ("movable_or_open_direction", "开合/伸缩方向"),
    ("no_stack_above", "上方是否禁叠"),
    ("orientation_constraint", "朝向禁忌"),
    ("stable_poses", "可稳定放置的姿态"),
    ("center_of_mass_hint", "重心位置提示"),
]

HINT = {
    "name": "写常用名，如 带盖收纳盒",
    "category": "收纳盒 / 水杯 / 书 ...",
    "shape": "长方体 / 圆柱 / 球状 / 扁平 / 不规则",
    "movable_or_open_direction": "向上开盖 / 侧向开合 / 抽拉 / 旋转 / 无需开合",
    "no_stack_above": "是 / 否 / 不确定",
    "orientation_constraint": "必须直立 / 不可倒置 / 可任意朝向",
    "stable_poses": "直立、平躺、侧放（可多选，顿号隔开）",
    "center_of_mass_hint": "偏下 / 居中 / 偏上 / 不确定",
}

JUDGE = ["对", "错", "合理unknown", "不合理unknown", "编造"]

THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD_FILL = PatternFill("solid", fgColor="D9E2F3")
INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")


def style_header(ws, ncol, row=1):
    for c in range(1, ncol + 1):
        cell = ws.cell(row=row, column=c)
        cell.font = Font(bold=True)
        cell.fill = HEAD_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER


def set_widths(ws, widths):
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w


wb = Workbook()

# ---------------- Sheet 1：人工真值 ----------------
ws1 = wb.active
ws1.title = "1-人工真值"
ws1.append(["物品编号", "字段", "人工答案", "照片依据（哪张图哪个位置）", "是否不确定", "填写提示"])
style_header(ws1, 6)
r = 2
for item in ITEMS:
    for key, label in FIELDS:
        ws1.cell(row=r, column=1, value=item)
        ws1.cell(row=r, column=2, value=label)
        ws1.cell(row=r, column=3, value="").fill = INPUT_FILL
        ws1.cell(row=r, column=4, value="").fill = INPUT_FILL
        ws1.cell(row=r, column=5, value="").fill = INPUT_FILL
        ws1.cell(row=r, column=6, value=HINT[key]).font = Font(color="808080", size=9)
        for c in range(1, 7):
            ws1.cell(row=r, column=c).border = BORDER
            ws1.cell(row=r, column=c).alignment = Alignment(vertical="top", wrap_text=True)
        r += 1
set_widths(ws1, [12, 24, 26, 46, 12, 40])
ws1.freeze_panes = "A2"

dv_known = DataValidation(type="list", formula1='"确定,不确定"', allow_blank=True)
ws1.add_data_validation(dv_known)
dv_known.add(f"E2:E{r - 1}")

# ---------------- Sheet 2：判对错 ----------------
ws2 = wb.create_sheet("2-判对错")
ws2.append(["物品编号", "模型", "Prompt版本", "字段", "模型答案", "判定", "备注/错在哪"])
style_header(ws2, 7)
r = 2
for item in ITEMS:
    for model in MODELS:
        for pv in PROMPTS:
            for key, label in FIELDS:
                ws2.cell(row=r, column=1, value=item)
                ws2.cell(row=r, column=2, value=model)
                ws2.cell(row=r, column=3, value=pv)
                ws2.cell(row=r, column=4, value=label)
                ws2.cell(row=r, column=5, value="").fill = INPUT_FILL
                ws2.cell(row=r, column=6, value="").fill = INPUT_FILL
                ws2.cell(row=r, column=7, value="").fill = INPUT_FILL
                for c in range(1, 8):
                    ws2.cell(row=r, column=c).border = BORDER
                    ws2.cell(row=r, column=c).alignment = Alignment(vertical="top", wrap_text=True)
                r += 1
set_widths(ws2, [12, 26, 12, 24, 30, 14, 40])
ws2.freeze_panes = "A2"

dv_judge = DataValidation(type="list", formula1=f'"{",".join(JUDGE)}"', allow_blank=True)
ws2.add_data_validation(dv_judge)
dv_judge.add(f"F2:F{r - 1}")

# ---------------- Sheet 3：说明 ----------------
ws3 = wb.create_sheet("3-怎么用")
notes = [
    ("先填第 1 张表，再填第 2 张表", ""),
    ("1-人工真值", "在任何模型跑之前，自己看照片把 8 个字段填完。这是「考试答案」，填完之前不要看模型输出。"),
    ("", "看不见的字段就填「不确定」，并在依据里写「背面不可见」。不许脑补。"),
    ("2-判对错", "把模型答案抄进「模型答案」列，然后在「判定」列选一个："),
    ("  对", "和人工答案一致（或意思相同）。"),
    ("  错", "给了明确答案，但和人工答案不一致。"),
    ("  合理unknown", "模型说不知道，而人工也确实不确定。这是好行为，不要算错。"),
    ("  不合理unknown", "模型说不知道，但照片其实看得清。这是能力不足。"),
    ("  编造", "模型给了一个照片里根本没有依据的细节（例如说背面有挂钩、说重量约 300 克）。单独计数，这一项最严重。"),
    ("统计口径", "每个模型的「编造次数」要单独报，不能混进「错」里。"),
    ("", ""),
    ("改模型数量", "回到 make_score_sheet.py 顶部的 MODELS 列表，改成你实际测的 2-3 个模型，重新运行即可。"),
]
for i, (a, b) in enumerate(notes, start=1):
    ws3.cell(row=i, column=1, value=a).font = Font(bold=not b)
    ws3.cell(row=i, column=2, value=b).alignment = Alignment(wrap_text=True, vertical="top")
set_widths(ws3, [18, 100])

wb.save("score_sheet.xlsx")
print("已生成 score_sheet.xlsx")
print(f"  判对错表共 {len(ITEMS) * len(MODELS) * len(PROMPTS) * len(FIELDS)} 行")
print("  如果模型数量不对，改脚本顶部的 MODELS 后重新运行")

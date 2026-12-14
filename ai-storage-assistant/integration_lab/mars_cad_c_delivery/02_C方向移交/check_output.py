# -*- coding: utf-8 -*-
r"""
检查一次模型输出是否"跑通了结构化输出"。
用法：
    python check_output.py                     # 自动挑 outputs 下最新的一个 json
    python check_output.py outputs/xxx/a.json  # 检查指定文件

判断标准（全过才算跑通）：
    1. 能被 json 解析
    2. fields 里 8 个字段齐全
    3. 每个字段都是对象，且有 value / evidence / source_type
    4. source_type 只能是那三个值
    5. value 为 null 时，unknown_reason 里必须有为它写的理由
"""

import glob
import json
import os
import sys

FIELDS = [
    "name", "category", "shape", "movable_or_open_direction",
    "no_stack_above", "orientation_constraint", "stable_poses", "center_of_mass_hint",
]
SOURCE_TYPES = {"photo_visible", "model_inferred", "unknown"}


def newest_json(root="outputs"):
    files = glob.glob(os.path.join(root, "**", "*.json"), recursive=True)
    if not files:
        sys.exit("outputs/ 下没有 json。先跑一次 run_vlm.py。")
    return max(files, key=os.path.getmtime)


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else newest_json()
    print(f"检查文件：{path}\n")

    try:
        # utf-8-sig：兼容用记事本另存后带 BOM 的文件，这是学生最常踩的坑之一
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
    except Exception as e:                                    # noqa: BLE001
        print(f"[不通过] JSON 解析失败：{e}")
        sys.exit(1)

    fields = data.get("fields") or {}
    reasons = data.get("unknown_reason") or {}
    problems = []

    # 1) 字段齐全
    missing = [k for k in FIELDS if k not in fields]
    extra = [k for k in fields if k not in FIELDS]
    if missing:
        problems.append(f"缺字段：{', '.join(missing)}")
    if extra:
        problems.append(f"多出未定义字段：{', '.join(extra)}（不算错，但要在 schema 里登记）")

    # 2) 逐个字段检查三件套
    print(f"{'字段':<28}{'value':<22}{'source_type':<16}状态")
    print("-" * 78)
    for k in FIELDS:
        v = fields.get(k)
        if not isinstance(v, dict):
            print(f"{k:<28}{'-':<22}{'-':<16}不是对象")
            problems.append(f"{k} 不是对象，没有三件套")
            continue

        val = v.get("value")
        st = v.get("source_type", "")
        has_ev = bool(str(v.get("evidence", "")).strip())
        short = str(val)
        if len(short) > 20:
            short = short[:19] + "…"

        row_problems = []
        if st not in SOURCE_TYPES:
            row_problems.append("source_type 非法")
        # evidence 只在"给了明确答案"时必填；unknown 的理由写在 unknown_reason 里
        if val is not None and not has_ev:
            row_problems.append("缺 evidence")
        if val is None and k not in reasons:
            row_problems.append("null 但没写 unknown_reason")
        problems.extend(f"{k}: {p}" for p in row_problems)

        print(f"{k:<28}{short:<22}{st:<16}{'OK' if not row_problems else ' / '.join(row_problems)}")

    # 5) 自相矛盾：给了明确答案，却仍然写了 unknown_reason
    for k, v in fields.items():
        if isinstance(v, dict) and v.get("value") is not None and k in reasons:
            problems.append(f"{k}: 有值却仍写了 unknown_reason（自相矛盾）")

    # 6) 值为 null 时，source_type 必须是 unknown
    for k, v in fields.items():
        if isinstance(v, dict) and v.get("value") is None and v.get("source_type") != "unknown":
            problems.append(f"{k}: value 为 null 但 source_type 是 {v.get('source_type')}，应为 unknown")

    print("-" * 78)

    # 软提示：编号被模板污染时提醒，但不算不通过
    ids = data.get("image_ids")
    if ids == [] or ids == ["img_001"]:
        print("[提示] image_ids 为空或是模板占位符，确认用的是新版 prompt")

    if problems:
        print(f"[不通过] 共 {len(problems)} 个问题：")
        for p in problems:
            print("   -", p)
        sys.exit(1)

    print("[通过] 结构完整，可以进入判对错环节。")
    print("\n下一步：把各字段的 value 抄进 score_sheet.xlsx 的「模型答案」列。")


if __name__ == "__main__":
    main()

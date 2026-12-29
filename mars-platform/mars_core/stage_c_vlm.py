"""
方向 C（多模态识别与物理属性）核心模块：
1. 完整保留 C 方向移交的 P1.1 严格 Prompt 与 8 字段 schema
2. 针对 2026-12-13 L4 原生 BF16 Qwen2.5-VL-7B 实测暴露的两大问题提供硬规则后处理与 3 次重复多数投票：
   - 强制修正 A_inferred_as_visible（重心/稳态/上方禁叠/朝向禁忌绝不允许标为 photo_visible）
   - 强制补齐 B_missing_ur（value 为 null 漏写 unknown_reason 时自动补标）并清理非空字段的冗余 unknown_reason
   - 3 次重复推理逐字段多数投票，并显式统计 flip_count 提示人工复核
3. 支持接入本地 vLLM/Ollama（Qwen2.5-VL-7B）或云端 OpenAI 兼容接口（qwen3-vl-plus）
"""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any
from .schemas import ItemVlmAttributes, VlmField

FIELDS = [
    "name",
    "category",
    "shape",
    "movable_or_open_direction",
    "no_stack_above",
    "orientation_constraint",
    "stable_poses",
    "center_of_mass_hint",
]

INFERRED_ONLY_FIELDS = {
    "no_stack_above",
    "orientation_constraint",
    "stable_poses",
    "center_of_mass_hint",
}

ALLOWED_ENUMS: dict[str, set[str]] = {
    "shape": {"长方体", "圆柱", "球状", "扁平", "不规则", "其他"},
    "movable_or_open_direction": {"向上开盖", "侧向开合", "抽拉", "旋转", "无需开合", "取出后使用", "无法判断"},
    "orientation_constraint": {"必须直立", "不可倒置", "可任意朝向", "无法判断"},
    "center_of_mass_hint": {"偏下", "居中", "偏上", "无法判断"},
}

PROMPT_P11_STRICT = """你是收纳助手。请观察这张（或这几张）柜格照片，为画面中的指定物品提取属性。

【最重要的规则：只看照片】
1. 照片里看不见的，一律给 null，并在 unknown_reason 里写一句话说明为什么看不见。
2. 不允许用生活常识把看不见的部分"补全"。例如看不到背面，不要描述背面。
3. 不允许输出毫米尺寸、重量、重心坐标、角度这些需要测量或计算才能得到的数值。
4. 不允许猜品牌和型号。
5. 宁可说"不知道"，也不要给一个听起来合理但没有依据的答案。

【P1.1 硬性约束】
A. source_type 只在"照片里直接看得见"时才能写 photo_visible；凡是靠外形推断的（重心、稳定姿态、上方能否叠放、朝向禁忌），一律 model_inferred。
B. value 不是 null 时不写 unknown_reason；unknown_reason 只用于 value 为 null 的字段。
C. value 为 null 时，source_type 必须写 unknown。
D. 不要在 evidence 里写"无法确认/未测试"后仍给明确答案。

只输出标准 JSON，不要 markdown 代码块。"""


def sanitize_single_vlm_output(raw_obj: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """对单次 VLM JSON 执行 P1.1 硬规则后处理修正，返回 (修正后对象, 修正日志列表)。"""
    fixes: list[str] = []
    fields = dict(raw_obj.get("fields", {}))
    ur = dict(raw_obj.get("unknown_reason", {})) if isinstance(raw_obj.get("unknown_reason"), dict) else {}

    cleaned_fields: dict[str, dict[str, Any]] = {}
    for k in FIELDS:
        entry = fields.get(k)
        if not isinstance(entry, dict):
            entry = {"value": None, "evidence": "", "source_type": "unknown"}
            fixes.append(f"补齐缺失字段:{k}")
        val = entry.get("value")
        ev = str(entry.get("evidence", "")).strip()
        st = str(entry.get("source_type", "unknown")).strip()

        # 修正空字符串 / 禁止伪未知
        if isinstance(val, str) and val.strip() == "":
            val = None
            fixes.append(f"空串转null:{k}")

        # 修正 D 规则自相矛盾
        if val is not None and val != "无法判断" and ("未测试" in ev or "无法确认" in ev):
            val = None
            fixes.append(f"D_矛盾降级为null:{k}")

        # 校验枚举
        if k == "no_stack_above" and val is not None and type(val) is not bool:
            fixes.append("禁叠必须是布尔值")
            val = None
        if k == "stable_poses" and val is not None:
            if isinstance(val, list) and val and all(isinstance(v, str) and v.strip() for v in val):
                val = sorted({v.strip() for v in val})
            else:
                fixes.append("稳态姿势需为非空字符串数组")
                val = None
        if k in ("name", "category") and val is not None and not isinstance(val, str):
            val = None
        if val is not None and k in ALLOWED_ENUMS and (not isinstance(val, str) or val not in ALLOWED_ENUMS[k]):
            fixes.append(f"枚举越界重置:{k}={val}")
            val = None

        if val is None:
            if st != "unknown":
                fixes.append(f"C_null修正source_type:{k}({st}->unknown)")
                st = "unknown"
            if not str(ur.get(k, "")).strip():
                ur[k] = ev if ev else "照片中缺少足够可视依据，自动标记为未知"
                fixes.append(f"B_自动补齐unknown_reason:{k}")
        else:
            if k in ur and str(ur[k]).strip():
                del ur[k]
                fixes.append(f"B_清除非空字段冗余unknown_reason:{k}")
            if k in INFERRED_ONLY_FIELDS and st == "photo_visible":
                st = "model_inferred"
                fixes.append(f"A_推断字段修正source_type:{k}(photo_visible->model_inferred)")
            elif st not in {"photo_visible", "model_inferred", "unknown"}:
                st = "model_inferred" if k in INFERRED_ONLY_FIELDS else "photo_visible"

        cleaned_fields[k] = {"value": val, "evidence": ev, "source_type": st}

    # 清除 unknown_reason 中多余的非 null 键
    ur = {k: str(v) for k, v in ur.items() if k in cleaned_fields and cleaned_fields[k]["value"] is None}
    return {
        "fields": cleaned_fields,
        "unknown_reason": ur,
        "notes": str(raw_obj.get("notes", "")).strip(),
    }, fixes


def demo_attributes(raw: dict) -> ItemVlmAttributes:
    """演示数据仅做一次格式清洗，不构造推理调用或投票次数。"""
    cleaned, _ = sanitize_single_vlm_output(raw)
    return ItemVlmAttributes(
        **{k: VlmField(value=f["value"], evidence="演示预设，不是实测", source_type="demo")
           for k, f in cleaned["fields"].items()},
        model_used="演示预设", vote_runs=0, unknown_reason=cleaned["unknown_reason"],
    )


def aggregate_vlm_runs(
    raw_runs: list[dict[str, Any]],
    model_used: str = "Qwen2.5-VL-7B-Instruct (BF16 + 3次投票)",
) -> ItemVlmAttributes:
    """对 3 次重复 VLM 输出先逐条做硬规则清洗，再逐字段多数投票并统计翻转数。"""
    if len(raw_runs) != 3:
        raise ValueError("必须提供三次调用；不足三次请人工复核")
    sanitized_list: list[dict[str, Any]] = []
    all_fixes: list[str] = []
    for idx, r in enumerate(raw_runs, 1):
        s_obj, fixes = sanitize_single_vlm_output(r)
        sanitized_list.append(s_obj)
        for fx in fixes:
            all_fixes.append(f"run{idx}:{fx}")

    merged_fields: dict[str, VlmField] = {}
    merged_ur: dict[str, str] = {}
    flip_count = 0

    for k in FIELDS:
        encoded = [json.dumps(s["fields"][k]["value"], ensure_ascii=False, sort_keys=True) for s in sanitized_list]
        unique_vals = set(encoded)
        if len(unique_vals) > 1:
            flip_count += 1
        winner_key, count = Counter(encoded).most_common(1)[0]
        if count < 2:
            merged_fields[k] = VlmField(evidence="三票无多数")
            merged_ur[k] = "三票无多数，需人工复核"
            continue
        # 选出第一个命中 winner 的记录以保留对应 evidence 与 source_type
        winner_idx = encoded.index(winner_key)
        w = sanitized_list[winner_idx]["fields"][k]
        merged_fields[k] = VlmField(value=w["value"], evidence=w["evidence"], source_type=w["source_type"])
        if w["value"] is None:
            merged_ur[k] = sanitized_list[winner_idx]["unknown_reason"].get(k, "照片中不可见")

    notes = sanitized_list[0].get("notes", "")
    if flip_count > 0:
        notes = f"{notes}（3 次重复调用检出 {flip_count} 个字段波动，已多数投票合并并建议人工复核）".strip()

    return ItemVlmAttributes(
        name=merged_fields["name"],
        category=merged_fields["category"],
        shape=merged_fields["shape"],
        movable_or_open_direction=merged_fields["movable_or_open_direction"],
        no_stack_above=merged_fields["no_stack_above"],
        orientation_constraint=merged_fields["orientation_constraint"],
        stable_poses=merged_fields["stable_poses"],
        center_of_mass_hint=merged_fields["center_of_mass_hint"],
        unknown_reason=merged_ur,
        notes=notes,
        model_used=model_used,
        vote_runs=len(raw_runs),
        review_fields=[k for k, field in merged_fields.items()
                       if field.value is None or field.value == "无法判断"],
        flip_count=flip_count,
        postprocess_fixes=all_fixes[:12],
    )


def parse_vlm_json_text(raw_text: str) -> dict[str, Any]:
    """容错解析模型返回的纯 JSON 或 ```json 代码块。"""
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip(), flags=re.S).strip()
    return json.loads(cleaned)

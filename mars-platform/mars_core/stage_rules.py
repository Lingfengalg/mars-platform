"""
MARS 自然语言收纳偏好 → 结构化可追溯规则引擎（吸纳立项书 TidyBot 偏好归纳 + 双源隔离护栏）：
- 将用户输入的中文口语偏好拆解为结构化 `PreferenceRule`（强制初始为 `LLM_DRAFT`）
- 自动绑定场景内真实 `item_id`，检测规则与已有规则/物品属性的冲突
- 严格遵循“草稿态仅预览不改排布，用户点确认变为 USER_CONFIRMED 后才喂入 OR-Tools CP-SAT”
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime

from .schemas import PreferenceRule, SceneItem


_ALIAS_HINTS: dict[str, list[str]] = {
    "杯": ["水杯", "保温杯", "马克杯", "杯子", "杯"],
    "药": ["药品", "药盒", "医药"],
    "盒": ["收纳盒", "工具盒", "文件盒", "零件盒", "纸巾盒", "抽纸"],
    "箱": ["收纳箱", "储物箱"],
    "插排": ["插排", "排插", "理线", "路由器", "电源"],
    "书": ["书", "教材", "本", "文件夹", "文件"],
    "蓝": ["蓝色", "蓝"],
    "橙": ["橙色", "橘", "橙"],
    "绿": ["绿色", "绿"],
    "黄": ["黄色", "黄"],
}


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _match_item(clause: str, items: list[SceneItem]) -> SceneItem | None:
    best_item: SceneItem | None = None
    best_score = 0
    for it in items:
        name = str(it.attributes.name.value or "")
        cat = str(it.attributes.category.value or "")
        score = 0
        if it.item_id in clause:
            score += 100
        if name and name in clause:
            score += 80 + len(name)
        if cat and cat in clause:
            score += 45 + len(cat)
        # 2-gram Chinese token overlap against name & category
        target_text = f"{name}{cat}"
        for n in (3, 2):
            for idx in range(max(0, len(target_text) - n + 1)):
                tok = target_text[idx : idx + n]
                if tok in clause and tok not in ("收纳", "物品", "一个", "这个"):
                    score += n * 8
        # Alias hint check
        for _, words in _ALIAS_HINTS.items():
            if any(w in clause for w in words) and any(w in target_text for w in words):
                score += 22
        if score > best_score:
            best_score = score
            best_item = it
    return best_item if best_score >= 16 else None


def _extract_clearance_mm(clause: str) -> float | None:
    m = re.search(r"(?:留空|净空|预留|上方留|上面留)\s*(\d+(?:\.\d+)?)\s*(mm|毫米|cm|厘米)?", clause, re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "mm").lower()
    if unit in ("cm", "厘米"):
        val *= 10.0
    return max(30.0, min(val, 400.0))


def parse_preference_rules(
    raw_text: str,
    items: list[SceneItem],
    existing_rules: list[PreferenceRule] | None = None,
) -> list[PreferenceRule]:
    """将一条或多句中文自然语言偏好解析为 `LLM_DRAFT` 规则列表，并自动标注潜在冲突。"""
    text = raw_text.strip()
    if not text:
        return []

    clauses = [c.strip() for c in re.split(r"[，,；;。！？\n]+|(?:并且|同时|另外|还有)", text) if c.strip()]
    existing = list(existing_rules or [])
    out: list[PreferenceRule] = []
    last_item: SceneItem | None = None

    for clause in clauses:
        matched = _match_item(clause, items)
        if matched is not None:
            last_item = matched
        else:
            matched = last_item

        detected: list[tuple[str, str, float | None]] = []

        # 1. IMMOBILE
        if any(k in clause for k in ("不要动", "不能动", "别动", "不许动", "固定", "不动", "原位")):
            detected.append(("IMMOBILE", "HARD", None))

        # 2. LID_CLEARANCE (explicit mm/cm)
        clr = _extract_clearance_mm(clause)
        if clr is not None:
            detected.append(("LID_CLEARANCE", "HARD", clr))

        # 3. NO_STACK_ABOVE
        if any(k in clause for k in ("不能压", "别压", "不要压", "禁叠", "不要叠", "不能叠", "上面别放", "上方别放", "上方不放")):
            detected.append(("NO_STACK_ABOVE", "HARD", None))

        # 4. PREFER_FRONT
        if any(k in clause for k in ("前排", "靠前", "最前面", "放前面", "每天", "高频", "常用", "顺手", "方便拿", "好拿")):
            detected.append(("PREFER_FRONT", "SOFT", None))

        # 5. PREFER_BOTTOM
        if any(k in clause for k in ("底层", "下层", "下面", "最底下", "放底下", "重物下沉")):
            detected.append(("PREFER_BOTTOM", "SOFT", None))

        # 6. PREFER_TOP_COMP
        if any(k in clause for k in ("上层", "顶层", "第二层", "放上格", "放上层")):
            detected.append(("PREFER_TOP_COMP", "SOFT", None))

        if not detected:
            continue

        for ctype, hardness, val_mm in detected:
            tid = matched.item_id if matched else None
            tlabel = str(matched.attributes.name.value or matched.item_id) if matched else "未匹配具体物品（全局倾向）"

            # Conflict inspection against existing confirmed rules + item fixed status
            conflicts: list[str] = []
            if matched is not None:
                is_immobile = (not matched.movable) or any(
                    r.target_item_id == tid and r.constraint_type == "IMMOBILE" and r.source == "USER_CONFIRMED"
                    for r in existing
                )
                if is_immobile and ctype in ("PREFER_FRONT", "PREFER_BOTTOM", "PREFER_TOP_COMP"):
                    conflicts.append(f"与「{tlabel}」固定不可移动冲突，确认后将保持原位优先")
                if ctype == "PREFER_BOTTOM" and any(
                    r.target_item_id == tid and r.constraint_type == "PREFER_TOP_COMP" and r.source == "USER_CONFIRMED"
                    for r in existing
                ):
                    conflicts.append(f"与已有「{tlabel}放上层」规则冲突")
                if ctype == "PREFER_TOP_COMP" and any(
                    r.target_item_id == tid and r.constraint_type == "PREFER_BOTTOM" and r.source == "USER_CONFIRMED"
                    for r in existing
                ):
                    conflicts.append(f"与已有「{tlabel}放底层」规则冲突")

            rule = PreferenceRule(
                rule_id=f"rule_{uuid.uuid4().hex[:8]}",
                raw_text=clause,
                target_item_id=tid,
                target_label=tlabel,
                constraint_type=ctype,  # type: ignore[arg-type]
                hardness=hardness,  # type: ignore[arg-type]
                source="LLM_DRAFT",
                value_mm=val_mm,
                conflict_note="；".join(conflicts) if conflicts else None,
                created_at=_now_str(),
            )
            out.append(rule)
            existing.append(rule)

    return out


def rule_type_label(rule: PreferenceRule) -> str:
    mapping = {
        "IMMOBILE": "固定不可移动",
        "NO_STACK_ABOVE": "上方禁止叠放",
        "PREFER_FRONT": "优先前排易取",
        "PREFER_BOTTOM": "优先放置下层",
        "PREFER_TOP_COMP": "优先放置上层",
        "LID_CLEARANCE": f"顶部留空 ≥ {int(rule.value_mm or 65)} mm",
    }
    return mapping.get(rule.constraint_type, rule.constraint_type)

"""TidyBot-inspired natural language preference summarization, category bottleneck, and conflicts.

Provides a pluggable interface for Direction B/E (Qwen3-VL / LLM adapter) with a deterministic
local parser baseline and SQLite request caching (`llm_cache`).
"""

import hashlib
import json
import re

from .models import (
    Item,
    PreferenceRule,
    RuleConflict,
    RuleDraftRequest,
    RuleDraftResponse,
    Scene,
)
from .store import Store

PROMPT_VERSION = "tidybot-mars-v1"
PROVIDER_NAME = "tidybot-rule-engine-v1 (Qwen3-VL interface ready)"


def build_tidybot_prompt_preview(scene: Scene, request: RuleDraftRequest) -> str:
    """Construct the TidyBot two-stage Pythonic prompt for external VLM/LLM adapters."""
    items_str = ", ".join(f'"{i.name}"' for i in scene.items)
    shelves_str = ", ".join(f'"{s.name}"' for s in scene.shelves)
    examples = "\n".join(
        f'pick_and_place("{pair[0]}", "{pair[1]}")'
        for pair in request.example_placements
        if len(pair) == 2
    )
    return (
        f"objects = [{items_str}]\n"
        f"receptacles = [{shelves_str}]\n"
        f"{examples}\n"
        f"# User request: {request.text}\n"
        f"# Summary:"
    )


def _match_target_item(clause: str, items: list[Item]) -> Item | None:
    for item in items:
        if item.name in clause or item.id in clause:
            return item
    # Fuzzy keyword match on core noun roots (e.g. "耳机" -> "耳机盒", "相机" -> "相机收纳盒")
    keywords = [
        ("耳机", "耳机"),
        ("相机", "相机"),
        ("工具", "工具"),
        ("路由", "路由"),
        ("参考书", "书"),
        ("书", "参考书"),
        ("文具", "文具"),
        ("线材", "线材"),
        ("日用", "日用"),
    ]
    for kw, target_sub in keywords:
        if kw in clause:
            for item in items:
                if target_sub in item.name or kw in item.name:
                    return item
    return None


def _match_shelf_id(clause: str, scene: Scene) -> str | None:
    for shelf in scene.shelves:
        if shelf.name in clause or shelf.id in clause:
            return shelf.id
    if "上层" in clause or "顶层" in clause or "二层" in clause:
        return scene.shelves[-1].id
    if "下层" in clause or "底层" in clause or "一层" in clause:
        return scene.shelves[0].id
    return None


def detect_rule_conflicts(scene: Scene, rules: list[PreferenceRule]) -> list[RuleConflict]:
    """Check conflicts between draft/confirmed rules, item locks, and shelf height limits."""
    items_by_id = {i.id: i for i in scene.items}
    shelves_by_id = {s.id: s for s in scene.shelves}
    conflicts: list[RuleConflict] = []

    immobile_rules: dict[str, PreferenceRule] = {}
    clearance_rules: dict[str, PreferenceRule] = {}
    shelf_rules: dict[str, PreferenceRule] = {}

    for rule in rules:
        if rule.target_scope != "item":
            continue
        if rule.constraint_type == "IMMOBILE":
            immobile_rules[rule.target_id] = rule
        elif rule.constraint_type == "CLEARANCE_ABOVE":
            clearance_rules[rule.target_id] = rule
        elif rule.constraint_type == "SHELF_PREFERENCE":
            shelf_rules[rule.target_id] = rule

    # 1. Check clearance vs shelf net height
    for item_id, c_rule in clearance_rules.items():
        item = items_by_id.get(item_id)
        if not item:
            continue
        clearance_mm = int(c_rule.params.get("clearance_mm", 120))
        target_shelf_id = str(
            shelf_rules[item_id].params.get("shelf_id", item.placement.shelf_id)
            if item_id in shelf_rules
            else item.placement.shelf_id
        )
        shelf = shelves_by_id.get(target_shelf_id)
        if shelf and item.size.height + clearance_mm > shelf.size.height:
            conflicts.append(
                RuleConflict(
                    conflict_id=f"conflict-height-{item_id}",
                    rule_ids=[c_rule.id],
                    item_ids=[item_id],
                    reason=(
                        f"「{item.name}」高度 {item.size.height} mm 加上要求的顶部开盖留空 "
                        f"{clearance_mm} mm（共 {item.size.height + clearance_mm} mm）超出"
                        f"「{shelf.name}」净高 {shelf.size.height} mm。"
                    ),
                    suggested_resolutions=[
                        (
                            f"将开盖留空高度调低至 "
                            f"{max(0, shelf.size.height - item.size.height)} mm 以内"
                        ),
                        "换用净高更大的层板或改放桌面开放区域",
                    ],
                )
            )

    # 2. Check immobile vs shelf relocation preference
    for item_id, s_rule in shelf_rules.items():
        item = items_by_id.get(item_id)
        if not item:
            continue
        target_shelf = str(s_rule.params.get("shelf_id", ""))
        is_locked = not item.movable or item_id in immobile_rules
        if is_locked and target_shelf and target_shelf != item.placement.shelf_id:
            lock_rule_ids = [s_rule.id]
            if item_id in immobile_rules:
                lock_rule_ids.insert(0, immobile_rules[item_id].id)
            conflicts.append(
                RuleConflict(
                    conflict_id=f"conflict-lock-{item_id}",
                    rule_ids=lock_rule_ids,
                    item_ids=[item_id],
                    reason=(
                        f"「{item.name}」被要求固定不动（当前在 {item.placement.shelf_id}），"
                        f"与“移至 {target_shelf}”的摆放偏好直接冲突。"
                    ),
                    suggested_resolutions=[
                        f"保留固定约束，移除将「{item.name}」移往其他层板的规则",
                        f"解锁「{item.name}」以允许跨层重排",
                    ],
                )
            )

    # 3. Check forbidden stacking / placing on top of clearance-protected item
    for rule in rules:
        if rule.constraint_type == "FORBIDDEN_STACK" and "stack_on_item_id" in rule.params:
            support_id = str(rule.params["stack_on_item_id"])
            if support_id in clearance_rules:
                c_rule = clearance_rules[support_id]
                sup_item = items_by_id.get(support_id)
                mov_item = items_by_id.get(rule.target_id)
                sup_name = sup_item.name if sup_item else support_id
                mov_name = mov_item.name if mov_item else rule.target_id
                conflicts.append(
                    RuleConflict(
                        conflict_id=f"conflict-stack-{rule.target_id}-{support_id}",
                        rule_ids=[rule.id, c_rule.id],
                        item_ids=[rule.target_id, support_id],
                        reason=(
                            f"建议将「{mov_name}」叠放在「{sup_name}」上方，但「{sup_name}」"
                            f"需要预留 {c_rule.params.get('clearance_mm', 120)} mm 开盖净空。"
                        ),
                        suggested_resolutions=[
                            f"保留「{sup_name}」开盖留空硬约束，拒绝叠放并将「{mov_name}」放前排",
                            "若工具盒极少打开，可将开盖规则降级为软偏好",
                        ],
                    )
                )

    return conflicts


def infer_rules_draft(
    scene: Scene, request: RuleDraftRequest, store: Store | None = None
) -> RuleDraftResponse:
    """Parse natural language + few-shot examples into summary, vocabulary, and draft rules."""
    cache_payload = {
        "prompt_version": PROMPT_VERSION,
        "scene_id": scene.id,
        "items": [(i.id, i.name, i.category, i.movable) for i in scene.items],
        "shelves": [(s.id, s.name, s.size.height) for s in scene.shelves],
        "text": request.text.strip(),
        "examples": request.example_placements,
    }
    cache_key = hashlib.sha256(
        json.dumps(cache_payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()

    if store is not None:
        cached = store.get_llm_cache(cache_key)
        if cached is not None:
            resp = RuleDraftResponse.model_validate(cached)
            return resp.model_copy(update={"cache_hit": True})

    clauses = [
        c.strip() for c in re.split(r"[；;。\n]+", request.text) if c and c.strip()
    ]
    draft_rules: list[PreferenceRule] = []
    summary_parts: list[str] = []
    rule_seq = 1

    def next_id() -> str:
        nonlocal rule_seq
        rid = f"rule-draft-{rule_seq}"
        rule_seq += 1
        return rid

    # 1. Process TidyBot-style few-shot placement examples: [[item_name, shelf_name], ...]
    cat_to_shelf: dict[str, str] = {}
    for pair in request.example_placements:
        if len(pair) != 2:
            continue
        item_match = _match_target_item(pair[0], scene.items)
        shelf_id = _match_shelf_id(pair[1], scene)
        if item_match and shelf_id:
            cat_to_shelf[item_match.category] = shelf_id

    for cat, shelf_id in cat_to_shelf.items():
        shelf_name = next((s.name for s in scene.shelves if s.id == shelf_id), shelf_id)
        draft_rules.append(
            PreferenceRule(
                id=next_id(),
                target_scope="category",
                target_id=cat,
                constraint_type="SHELF_PREFERENCE",
                hardness="SOFT",
                source="LLM_DRAFT",
                raw_text=f"由示例归纳：{cat}类优先放入{shelf_name}",
                params={"shelf_id": shelf_id},
            )
        )
        summary_parts.append(f"将「{cat}」类物品归纳至{shelf_name}")

    # 2. Process natural language clauses
    for clause in clauses:
        target = _match_target_item(clause, scene.items)
        # Check stacking conflict clause like "把耳机放在相机收纳盒/工具盒上面"
        if ("上面" in clause or "上方" in clause or "叠放" in clause) and (
            "放" in clause or "叠" in clause
        ):
            mentioned = [i for i in scene.items if i.name in clause or i.id in clause]
            if len(mentioned) < 2:
                # Try keyword pairs
                cand_a = _match_target_item(clause.split("放")[0], scene.items)
                cand_b = _match_target_item(clause.split("放")[-1], scene.items)
                if cand_a and cand_b and cand_a.id != cand_b.id:
                    mentioned = [cand_a, cand_b]
            if len(mentioned) >= 2:
                mov_item, sup_item = mentioned[0], mentioned[1]
                draft_rules.append(
                    PreferenceRule(
                        id=next_id(),
                        target_scope="item",
                        target_id=mov_item.id,
                        constraint_type="FORBIDDEN_STACK",
                        hardness="SOFT",
                        source="LLM_DRAFT",
                        raw_text=clause,
                        params={"stack_on_item_id": sup_item.id},
                    )
                )
                summary_parts.append(f"尝试将「{mov_item.name}」叠放于「{sup_item.name}」上方（待检）")
                continue

        if target is not None:
            if any(k in clause for k in ["不要动", "不动", "固定", "锁定", "保持原位"]):
                draft_rules.append(
                    PreferenceRule(
                        id=next_id(),
                        target_scope="item",
                        target_id=target.id,
                        constraint_type="IMMOBILE",
                        hardness="HARD",
                        source="LLM_DRAFT",
                        raw_text=clause,
                        params={"lock_in_place": True},
                    )
                )
                summary_parts.append(f"锁定「{target.name}」保持原位不移动")
            if any(k in clause for k in ["每天", "常用", "高频", "经常", "前排", "好拿", "顺手"]):
                draft_rules.append(
                    PreferenceRule(
                        id=next_id(),
                        target_scope="item",
                        target_id=target.id,
                        constraint_type="ACCESS_PREFERENCE",
                        hardness="SOFT",
                        source="LLM_DRAFT",
                        raw_text=clause,
                        params={"prefer_front_y": True, "usage_freq": "high"},
                    )
                )
                summary_parts.append(f"将高频使用的「{target.name}」优先排布在前缘易取区")
            if any(k in clause for k in ["打开", "开盖", "翻盖", "留空", "净空", "掀开"]):
                mm_match = re.search(r"(\d+)\s*(?:mm|毫米)", clause, re.I)
                cm_match = re.search(r"(\d+)\s*(?:cm|厘米)", clause, re.I)
                clearance_mm = (
                    int(mm_match.group(1))
                    if mm_match
                    else (int(cm_match.group(1)) * 10 if cm_match else 120)
                )
                draft_rules.append(
                    PreferenceRule(
                        id=next_id(),
                        target_scope="item",
                        target_id=target.id,
                        constraint_type="CLEARANCE_ABOVE",
                        hardness="HARD",
                        source="LLM_DRAFT",
                        raw_text=clause,
                        params={"clearance_mm": clearance_mm},
                    )
                )
                summary_parts.append(
                    f"为「{target.name}」顶部预留 {clearance_mm} mm 开盖活动净空"
                )
            shelf_id = _match_shelf_id(clause, scene)
            if shelf_id and not any(k in clause for k in ["打开", "留空", "净空"]):
                shelf_name = next((s.name for s in scene.shelves if s.id == shelf_id), shelf_id)
                draft_rules.append(
                    PreferenceRule(
                        id=next_id(),
                        target_scope="item",
                        target_id=target.id,
                        constraint_type="SHELF_PREFERENCE",
                        hardness="SOFT",
                        source="LLM_DRAFT",
                        raw_text=clause,
                        params={"shelf_id": shelf_id},
                    )
                )
                summary_parts.append(f"将「{target.name}」优先归置到{shelf_name}")
        else:
            # Category-level clause e.g. "数码类放上层" or "学习类放底层"
            for cat in sorted({i.category for i in scene.items}):
                if cat in clause:
                    shelf_id = _match_shelf_id(clause, scene)
                    if shelf_id:
                        shelf_name = next(
                            (s.name for s in scene.shelves if s.id == shelf_id), shelf_id
                        )
                        draft_rules.append(
                            PreferenceRule(
                                id=next_id(),
                                target_scope="category",
                                target_id=cat,
                                constraint_type="SHELF_PREFERENCE",
                                hardness="SOFT",
                                source="LLM_DRAFT",
                                raw_text=clause,
                                params={"shelf_id": shelf_id},
                            )
                        )
                        summary_parts.append(f"将「{cat}」类物品统一归置到{shelf_name}")

    # TidyBot Vocabulary Bottleneck: extract concise active categories
    extracted_categories = sorted(
        {i.category for i in scene.items}
        | {r.target_id for r in draft_rules if r.target_scope == "category"}
    )
    summary = (
        "# Summary: " + "；".join(summary_parts) + "。"
        if summary_parts
        else "# Summary: 未从输入中识别出特定物品或层板规则，请指定物品名及约束。"
    )

    combined_rules = list(scene.rules) + draft_rules
    conflicts = detect_rule_conflicts(scene, combined_rules)

    response = RuleDraftResponse(
        summary=summary,
        extracted_categories=extracted_categories,
        draft_rules=draft_rules,
        conflicts=conflicts,
        provider=PROVIDER_NAME,
        cache_hit=False,
    )
    if store is not None:
        store.set_llm_cache(
            cache_key,
            model=PROVIDER_NAME,
            prompt_version=PROMPT_VERSION,
            payload=response.model_dump(),
        )
    return response

"""
[声明：自行构造、非官方复现 — MARS 桌面收纳场景结构化规则与冲突检测最小验证原型]

本脚本不属于 TidyBot 官方代码或官方复现结果，而是根据交接文档第 2、5.2、5.3 节要求
自行构造的验证实验，用于对比 TidyBot 规则接口与 MARS 所需三维/约束规则接口的差异，
并验证“自然语言要求 -> 结构化约束 -> 冲突检测 -> 可执行搬动步骤”的落地链路。
"""

from dataclasses import dataclass, asdict
from typing import Dict, List, Optional, Tuple
import json


@dataclass
class ConstraintRule:
    rule_id: str
    object_id: str
    constraint_type: str  # IMMOBILE | CLEARANCE_ABOVE | ACCESS_ZONE | FORBIDDEN_STACK | PLACE_ON
    hardness: str           # HARD | SOFT
    source: str             # USER_CONFIRMED | LLM_DRAFT | GEOMETRY_DERIVED
    params: Dict
    raw_utterance: str


@dataclass
class SceneObject:
    object_id: str
    name: str
    size_xyz: Tuple[float, float, float]  # (width_x, depth_y, height_z) in meters
    pos_xy: Tuple[float, float]           # center (x, y) on desk; x in [0, 1.2], y=0(front)..0.6(back)
    movable: bool
    usage_freq: str                       # high | medium | low
    lid_open_clearance_z: float = 0.0     # required free vertical space above object


def tidybot_schema_projection(objects: List[SceneObject]) -> Dict:
    """展示若硬套 TidyBot server/preferences/*.yml 接口只能表达的信息（显著信息丢失）"""
    return {
        "schema_source": "TidyBot server/summarization.ipynb -> preferences/*.yml",
        "categories": [o.name for o in objects],
        "placements": {o.name: "desk" for o in objects},
        "primitives": {o.name: "place" for o in objects},
        "lost_information": [
            "路由器不可移动 (movable=False)",
            "耳机高频使用 -> 优先前排易取区域",
            "工具盒常开 -> 顶部需预留开盖净空且禁止上方堆叠",
            "三维尺寸、桌面边界、碰撞与先搬动顺序",
        ],
    }


def parse_mars_rules(utterances: List[Tuple[str, str]]) -> List[ConstraintRule]:
    """
    模拟：多模态/LLM 解析自然语言生成草稿规则 + 用户核对确认后的结构化规则接口。
    输入: [(utterance, confirmation_status)]
    """
    rules: List[ConstraintRule] = []
    for idx, (text, status) in enumerate(utterances, start=1):
        if "路由器" in text and ("不要动" in text or "固定" in text):
            rules.append(
                ConstraintRule(
                    rule_id=f"R{idx}",
                    object_id="obj_router",
                    constraint_type="IMMOBILE",
                    hardness="HARD",
                    source=status,
                    params={"lock_pose": True},
                    raw_utterance=text,
                )
            )
        if "耳机" in text and ("每天" in text or "常用" in text):
            rules.append(
                ConstraintRule(
                    rule_id=f"R{idx}",
                    object_id="obj_headphones",
                    constraint_type="ACCESS_ZONE",
                    hardness="SOFT",
                    source=status,
                    params={"preferred_y_range": [0.05, 0.25], "weight": 0.9},
                    raw_utterance=text,
                )
            )
        if "工具盒" in text and ("打开" in text or "留空" in text):
            rules.append(
                ConstraintRule(
                    rule_id=f"R{idx}",
                    object_id="obj_toolbox",
                    constraint_type="CLEARANCE_ABOVE",
                    hardness="HARD",
                    source=status,
                    params={"min_clearance_z": 0.22, "allow_stack_on_top": False},
                    raw_utterance=text,
                )
            )
        if "耳机" in text and "工具盒" in text and "上面" in text:
            rules.append(
                ConstraintRule(
                    rule_id=f"R{idx}",
                    object_id="obj_headphones",
                    constraint_type="PLACE_ON",
                    hardness="SOFT",
                    source=status,
                    params={"target_support_id": "obj_toolbox"},
                    raw_utterance=text,
                )
            )
    return rules


def detect_conflicts(objects: Dict[str, SceneObject], rules: List[ConstraintRule]) -> List[Dict]:
    conflicts = []
    clearance_targets = {
        r.object_id: r for r in rules if r.constraint_type == "CLEARANCE_ABOVE"
    }
    for r in rules:
        if r.constraint_type == "PLACE_ON":
            sup_id = r.params.get("target_support_id")
            if sup_id in clearance_targets:
                cr = clearance_targets[sup_id]
                conflicts.append(
                    {
                        "conflict_id": "C1",
                        "type": "PREFERENCE_VS_FUNCTIONAL_CLEARANCE",
                        "rule_a": {"rule_id": r.rule_id, "hardness": r.hardness, "source": r.source, "desc": r.raw_utterance},
                        "rule_b": {"rule_id": cr.rule_id, "hardness": cr.hardness, "source": cr.source, "desc": cr.raw_utterance},
                        "explanation": f"不能将 {objects[r.object_id].name} 放在 {objects[sup_id].name} 上方，否则违反“{cr.raw_utterance}”（需预留 {cr.params['min_clearance_z']}m 开盖净空）。",
                        "ui_options": [
                            f"保留硬约束 {cr.rule_id}（工具盒上方留空），拒绝/降级 {r.rule_id}，将耳机改放到桌面高频前排区",
                            f"若确需临时叠放，将 {r.rule_id} 降级为可中断暂放（开盒前提示用户先移开耳机）",
                        ],
                    }
                )
    return conflicts


def boxes_overlap_2d(pos_a, size_a, pos_b, size_b, margin=0.03) -> bool:
    ax, ay = pos_a
    aw, ad = size_a[0] + margin, size_a[1] + margin
    bx, by = pos_b
    bw, bd = size_b[0] + margin, size_b[1] + margin
    return abs(ax - bx) < (aw + bw) / 2 and abs(ay - by) < (ad + bd) / 2


def plan_desk_layout(objects: Dict[str, SceneObject], rules: List[ConstraintRule]):
    desk_w, desk_d = 1.20, 0.60  # 1.2m x 0.6m desk; y=0 is front edge (near user)
    # 1. 过滤冲突后的有效规则（HARD 规则优先）
    hard_immobile = {r.object_id for r in rules if r.constraint_type == "IMMOBILE" and r.hardness == "HARD"}

    # 2. 目标布局（简化的可解释网格搜索，模拟 OR-Tools CP-SAT 前的规则+几何校验）
    target_poses = {}
    for oid in hard_immobile:
        target_poses[oid] = objects[oid].pos_xy

    # 工具盒：可后移到远离前排的位置（避开固定路由器，且桌面无上方层板遮挡，满足开盖净空）
    toolbox_candidates = [(0.35, 0.42), (0.60, 0.42), (0.25, 0.40)]
    for cand in toolbox_candidates:
        if all(not boxes_overlap_2d(cand, objects["obj_toolbox"].size_xyz, target_poses[f], objects[f].size_xyz) for f in target_poses):
            target_poses["obj_toolbox"] = cand
            break

    # 耳机：高频取用，优先前排 [0.12, 0.22] 区间，避开路由器与工具盒
    hp_candidates = [(0.35, 0.14), (0.55, 0.14), (0.75, 0.14)]
    for cand in hp_candidates:
        if all(not boxes_overlap_2d(cand, objects["obj_headphones"].size_xyz, target_poses[f], objects[f].size_xyz) for f in target_poses):
            target_poses["obj_headphones"] = cand
            break

    # 3. 确定搬动顺序（若目标位置与另一待移物品当前位置重叠，需先搬走占用者或临时暂存）
    steps = []
    # 初始布局：工具盒在 (0.35, 0.18) 占用了前排黄金位置；耳机在 (0.65, 0.42) 被放到后排
    hp_curr = objects["obj_headphones"].pos_xy
    tb_target = target_poses["obj_toolbox"]
    if boxes_overlap_2d(tb_target, objects["obj_toolbox"].size_xyz, hp_curr, objects["obj_headphones"].size_xyz):
        steps.append(f"步骤 1：先将 [耳机] 从后排 {hp_curr} 拿起（或暂放前排空位），腾出后排位置。")
        steps.append(f"步骤 2：将 [工具盒] 从前排 {objects['obj_toolbox'].pos_xy} 移至后排 {tb_target}（上方预留 >=0.22m 开盖净空，不叠放任何物品）。")
        steps.append(f"步骤 3：将 [耳机] 放置到前排易取区 {target_poses['obj_headphones']}。")
    else:
        steps.append(f"步骤 1：将 [工具盒] 移至后排 {tb_target}。")
        steps.append(f"步骤 2：将 [耳机] 移至前排易取区 {target_poses['obj_headphones']}。")
    steps.append(f"保持不变：[路由器] 位于 {target_poses['obj_router']}（用户硬约束：固定不移动）。")

    return {"desk_bounds_xy": [desk_w, desk_d], "target_poses": target_poses, "steps": steps}


def main():
    objects = {
        "obj_router": SceneObject("obj_router", "路由器", (0.22, 0.16, 0.18), (0.98, 0.46), movable=False, usage_freq="background"),
        "obj_toolbox": SceneObject("obj_toolbox", "工具盒", (0.30, 0.22, 0.12), (0.35, 0.18), movable=True, usage_freq="medium", lid_open_clearance_z=0.22),
        "obj_headphones": SceneObject("obj_headphones", "耳机", (0.20, 0.18, 0.08), (0.38, 0.42), movable=True, usage_freq="high"),
    }

    print("=== 1. TidyBot 原生规则 Schema 投影（用于对照其表达能力边界） ===")
    print(json.dumps(tidybot_schema_projection(list(objects.values())), ensure_ascii=False, indent=2))

    utterances = [
        ("路由器不要动", "USER_CONFIRMED"),
        ("耳机每天使用", "USER_CONFIRMED"),
        ("盒盖要能打开，工具盒上方留空", "USER_CONFIRMED"),
        ("把耳机放到工具盒上面更省空间", "LLM_DRAFT"),  # 故意构造与开盖留空冲突的模型/用户草稿
    ]
    rules = parse_mars_rules(utterances)
    print("\n=== 2. MARS 结构化规则解析结果 ===")
    print(json.dumps([asdict(r) for r in rules], ensure_ascii=False, indent=2))

    conflicts = detect_conflicts(objects, rules)
    print("\n=== 3. 冲突检测与用户确认界面输出 ===")
    print(json.dumps(conflicts, ensure_ascii=False, indent=2))

    plan = plan_desk_layout(objects, rules)
    print("\n=== 4. 冲突消解后的可执行布局与搬动步骤 ===")
    print(json.dumps(plan, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

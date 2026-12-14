"""Replaceable deterministic baseline & CP-SAT solver interface, with move-step ordering."""

from uuid import uuid4

from .geometry import fits, footprint, overlaps, validate_layout
from .models import (
    Item,
    MoveStep,
    Placement,
    Plan,
    PlanAlgorithm,
    PlanMode,
    Scene,
    Shelf,
)


def _candidate_in_compartment(
    item: Item,
    shelf: Shelf,
    column: int,
    placed: dict[str, Placement],
    items: dict[str, Item],
    prefer_back_y: bool = False,
) -> Placement | None:
    """First free candidate inside one compartment, keeping the historical scan order."""
    xs, ys = {0}, {0}
    for other_id, pos in placed.items():
        if pos.shelf_id == shelf.id and pos.column == column:
            w, d = footprint(items[other_id], pos)
            xs.add(pos.x + w)
            ys.add(pos.y + d)
    if prefer_back_y:
        for rot in [False, True] if item.allow_rotation else [False]:
            probe = Placement(shelf_id=shelf.id, column=column, x=0, y=0, rotated=rot)
            _, d = footprint(item, probe)
            if shelf.size.depth - d >= 0:
                ys.add(shelf.size.depth - d)
    ordered_ys = sorted(ys, reverse=prefer_back_y)
    for y in ordered_ys:
        for x in sorted(xs):
            for rotation in [False, True] if item.allow_rotation else [False]:
                pos = Placement(shelf_id=shelf.id, column=column, x=x, y=y, rotated=rotation)
                if fits(item, pos, shelf) and not any(
                    overlaps(item, pos, items[other_id], other)
                    for other_id, other in placed.items()
                ):
                    return pos
    return None


def _apply_confirmed_rules_to_items(
    scene: Scene, active_items: list[Item]
) -> tuple[dict[str, Item], dict[str, str]]:
    """Return effective item copies with confirmed rules applied, plus preferred shelf map."""
    effective: dict[str, Item] = {i.id: i.model_copy(deep=True) for i in active_items}
    preferred_shelf: dict[str, str] = {}

    for rule in scene.rules:
        if rule.source != "USER_CONFIRMED":
            continue
        targets = (
            [effective[rule.target_id]]
            if rule.target_scope == "item" and rule.target_id in effective
            else [
                i
                for i in effective.values()
                if rule.target_scope == "category" and i.category == rule.target_id
            ]
        )
        for target in targets:
            if rule.constraint_type == "IMMOBILE":
                target.movable = False
            elif rule.constraint_type == "CLEARANCE_ABOVE":
                clearance = int(rule.params.get("clearance_mm", 120))
                target.clearance_above_mm = max(target.clearance_above_mm, clearance)
            elif rule.constraint_type == "ACCESS_PREFERENCE":
                target.usage_freq = "high"
            elif rule.constraint_type == "SHELF_PREFERENCE":
                shelf_id = str(rule.params.get("shelf_id", ""))
                if shelf_id:
                    preferred_shelf[target.id] = shelf_id

    return effective, preferred_shelf


def build_move_steps(
    scene: Scene, items: dict[str, Item], placements: dict[str, Placement]
) -> list[MoveStep]:
    """Order physical rearrangement actions and insert temporary buffer moves when blocked."""
    shelves = {s.id: s for s in scene.shelves}
    moved_ids = [
        item_id
        for item_id, target in placements.items()
        if item_id in items and target != items[item_id].placement
    ]
    if not moved_ids:
        return []

    def fmt_pos(pos: Placement) -> str:
        sname = shelves[pos.shelf_id].name if pos.shelf_id in shelves else pos.shelf_id
        return f"{sname}(第{pos.column + 1}列, x={pos.x}, y={pos.y})"

    # If A's target overlaps B's current home (where B also moves), B moves first.
    blocking_graph: dict[str, set[str]] = {i: set() for i in moved_ids}
    for a in moved_ids:
        target_a = placements[a]
        for b in moved_ids:
            if a == b:
                continue
            if overlaps(items[a], target_a, items[b], items[b].placement):
                blocking_graph[a].add(b)  # a depends on b vacating first

    remaining = list(moved_ids)
    steps: list[MoveStep] = []
    step_idx = 1
    buffered: set[str] = set()

    while remaining:
        ready = [
            i
            for i in remaining
            if all(dep not in remaining or dep in buffered for dep in blocking_graph[i])
        ]
        if not ready:
            # Cycle detected (e.g. A and B swap places): move the first item in cycle to buffer
            victim = remaining[0]
            v_item = items[victim]
            steps.append(
                MoveStep(
                    step_index=step_idx,
                    item_id=victim,
                    item_name=v_item.name,
                    action="move_to_buffer",
                    from_desc=fmt_pos(v_item.placement),
                    to_desc="桌面临时中转区 (Buffer)",
                    reason="腾出原位置以解除与其它待移物品的位置互换占用",
                )
            )
            step_idx += 1
            buffered.add(victim)
            continue

        chosen = ready[0]
        c_item = items[chosen]
        from_str = (
            "桌面临时中转区 (Buffer)" if chosen in buffered else fmt_pos(c_item.placement)
        )
        reason_parts = []
        if c_item.usage_freq == "high":
            reason_parts.append("高频使用优先移至前排易取区")
        if c_item.clearance_above_mm > 0:
            reason_parts.append(f"顶部预留 {c_item.clearance_above_mm} mm 开盖净空")
        if not reason_parts:
            reason_parts.append("按规整度与防碰撞约束归置")

        steps.append(
            MoveStep(
                step_index=step_idx,
                item_id=chosen,
                item_name=c_item.name,
                action="move_to_target",
                from_desc=from_str,
                to_desc=fmt_pos(placements[chosen]),
                reason="；".join(reason_parts),
            )
        )
        step_idx += 1
        remaining.remove(chosen)

    return steps


def plan_scene(
    scene: Scene,
    mode: PlanMode = "access_first",
    algorithm: PlanAlgorithm = "greedy-shelf-v1",
) -> Plan:
    """Generate a layout proposal without mutating input scene or persistent inventory."""
    active_raw = [i for i in scene.items if i.status == "stored"]
    items, preferred_shelf = _apply_confirmed_rules_to_items(scene, active_raw)
    shelves_by_id = {s.id: s for s in scene.shelves}

    placed = {i.id: i.placement.model_copy() for i in items.values() if not i.movable}
    unplaced: list[str] = []

    freq_rank = {"high": 0, "medium": 1, "low": 2}
    has_custom_priorities = (
        any(i.usage_freq != "medium" or i.clearance_above_mm > 0 for i in items.values())
        or bool(preferred_shelf)
        or mode == "min_move"
    )

    movable_items = [i for i in items.values() if i.movable]
    if has_custom_priorities and mode == "access_first":
        # High-frequency items first so they claim front-edge (y=0) positions first
        movable_items.sort(
            key=lambda i: (
                freq_rank.get(i.usage_freq, 1),
                -i.size.width * i.size.depth,
                i.id,
            )
        )
    else:
        movable_items.sort(key=lambda i: (-i.size.width * i.size.depth, i.id))

    for item in movable_items:
        chosen: Placement | None = None

        # In min_move mode, keep current placement if valid and not violating shelf preference
        if mode == "min_move":
            curr_shelf = shelves_by_id.get(item.placement.shelf_id)
            pref_sid = preferred_shelf.get(item.id)
            if (
                curr_shelf is not None
                and (pref_sid is None or pref_sid == curr_shelf.id)
                and fits(item, item.placement, curr_shelf)
                and not any(
                    overlaps(item, item.placement, items[other_id], other)
                    for other_id, other in placed.items()
                )
            ):
                chosen = item.placement.model_copy()

        if chosen is None:
            ordered_shelves = list(scene.shelves)
            if item.id in preferred_shelf:
                target_sid = preferred_shelf[item.id]
                ordered_shelves.sort(key=lambda s: 0 if s.id == target_sid else 1)

            prefer_back = has_custom_priorities and (
                item.usage_freq == "low" or item.clearance_above_mm > 0
            )
            for shelf in ordered_shelves:
                for column in range(shelf.columns):
                    chosen = _candidate_in_compartment(
                        item, shelf, column, placed, items, prefer_back_y=prefer_back
                    )
                    if chosen:
                        break
                if chosen:
                    break

        if chosen:
            placed[item.id] = chosen
        else:
            unplaced.append(item.id)

    # Validate against a transient scene containing effective rules/clearance
    validation_scene = scene.model_copy(
        update={
            "items": [
                orig.model_copy(
                    update={
                        "movable": items[orig.id].movable,
                        "clearance_above_mm": items[orig.id].clearance_above_mm,
                    }
                )
                if orig.id in items
                else orig
                for orig in scene.items
            ]
        }
    )
    errors = validate_layout(validation_scene, placed)
    success = not unplaced and not errors
    steps = build_move_steps(scene, items, placed) if success else []

    mode_label = (
        "日常取用优先（高频靠前）" if mode == "access_first" else "整理少搬动（尽量保留原位）"
    )
    algo_note = (
        "CP-SAT 接口预留模式（当前回退至规则增强基线，待方向 C 接入 ortools.sat.python.cp_model）。"
        if algorithm == "cpsat-interface-v1"
        else "贪心基线，不保证最优；未验证拿取路径、入口、承重或测量误差。"
    )
    confirmed_cnt = sum(1 for r in scene.rules if r.source == "USER_CONFIRMED")

    return Plan(
        id=str(uuid4()),
        input_version=scene.version,
        algorithm=algorithm,
        mode=mode,
        status="FEASIBLE" if success else "NO_SOLUTION_FOUND",
        placements=placed if success else {},
        unplaced_item_ids=unplaced,
        moved_count=sum(p != items[i].placement for i, p in placed.items()) if success else 0,
        steps=steps,
        notes=[
            algo_note,
            f"当前规划偏好模式：{mode_label}；已生效确认规则 {confirmed_cnt} 条。",
            "仅为建议，实际执行并确认后才会更新库存。",
        ]
        + errors,
    )

"""复核工作台 SceneState 导出。不修改输入、不信任规划器自报的成功、净空或固定标志。"""

from __future__ import annotations

from itertools import combinations
from math import isfinite

from mars_core.resting import check_resting_pose
from mars_core.furnishings import furniture_lock, is_furniture
from mars_core.poly import envelope_for, part_gap, polygon_gap, rotate_xy, within_polygon
from mars_core.support import platform_xy, supported_by, top_info
from mars_core.schemas import CabinetL25Param, MoveStep, PreferenceRule, SceneItem, SceneState, StoragePlan

from .evidence import AXES
from .motion import EPS, Box, Layout, blockers, search_order, simulate


def _index(records, attr):
    result = {}
    for obj in records:
        key = getattr(obj, attr)
        if not key.strip() or key in result:
            raise ValueError(f"{attr} 为空或重复")
        result[key] = obj
    return result


def _lengths(*values, zero=False):
    if not all(isfinite(v) and (v >= 0 if zero else v > 0) for v in values):
        raise ValueError("尺寸、间隙或尺度无效")


def _cabinet(cabinet):
    comps = _index(cabinet.compartments, "comp_id")
    last = 0
    if not comps or abs(min(c.shelf_z_bottom for c in comps.values())) > EPS:
        raise ValueError("缺柜格或底层原点不为零")
    for c in sorted(comps.values(), key=lambda x: x.shelf_z_bottom):
        _lengths(c.inner_width_x, c.inner_depth_y, c.clear_height_z, c.shelf_z_top)
        _lengths(c.shelf_z_bottom, zero=True)
        if c.shelf_z_bottom < last - EPS or abs(c.shelf_z_top - c.shelf_z_bottom - c.clear_height_z) > EPS:
            raise ValueError("层间重叠或净高与边界矛盾")
        last = c.shelf_z_top
    return comps


def _bounds(key, box, comp, phase, errors):
    lower = (0, 0, comp.shelf_z_bottom)
    upper = (comp.inner_width_x, comp.inner_depth_y, comp.shelf_z_top)
    for i, axis in enumerate(AXES):
        deficit = max(lower[i] - box.lo[i], box.hi[i] - upper[i])
        if deficit > EPS:
            errors.append(dict(code="OUT_OF_BOUNDS", item=key, phase=phase, axis=axis, deficit_mm=deficit))


def _policy(rules, stored, lid_mm, review):
    fixed, no_stack = set(), set()
    lids = {}
    for key, item in stored.items():
        attr = item.attributes
        op = attr.movable_or_open_direction.value
        if not item.movable or item.role == "obstacle" or furniture_lock(item):
            fixed.add(key)
        if (attr.no_stack_above.value is not False or op == "向上开盖"
                or (attr.shape.value == "圆柱" and attr.orientation_constraint.value == "必须直立")):
            no_stack.add(key)
        lids[key] = lid_mm if op == "向上开盖" else 0
        if item.review_status != "confirmed":
            review.append(dict(code="DRAFT", item=key))
        if item.geometry.unreliable_axes or item.geometry.symmetry_completed:
            review.append(dict(code="VERIFY_AXES", item=key, axes=item.geometry.unreliable_axes,
                               completed=item.geometry.symmetry_completed))
        if (op not in ("无需开合", "取出后使用", "向上开盖") or type(attr.no_stack_above.value) is not bool
                or not attr.orientation_constraint.value or not attr.stable_poses.value):
            review.append(dict(code="VERIFY_ACTION", item=key))
    for rule in _index(rules, "rule_id").values():
        if rule.source != "USER_CONFIRMED":
            continue
        key = rule.target_item_id
        if key not in stored or rule.conflict_note:
            review.append(dict(code="RULE_UNRESOLVED", rule=rule.rule_id))
            continue
        if rule.constraint_type == "IMMOBILE":
            fixed.add(key)
        elif rule.constraint_type == "NO_STACK_ABOVE":
            no_stack.add(key)
        elif rule.constraint_type == "LID_CLEARANCE":
            if rule.value_mm is None:
                raise ValueError("已确认净空规则缺少毫米值")
            _lengths(rule.value_mm)
            lids[key] = max(lids[key], rule.value_mm)
        elif rule.hardness == "HARD":
            review.append(dict(code="UNSUPPORTED_HARD_RULE", rule=rule.rule_id))
    return fixed, no_stack, lids


def _pairs(layout, phase, errors, gap=0):
    for (ka, a), (kb, b) in combinations(layout.items(), 2):
        if a.comp != b.comp or a.separation(b, 2) >= -EPS:
            continue
        clearance = max(a.separation(b, 0), a.separation(b, 1))
        if clearance + EPS < gap and a.parts and b.parts:
            clearance = part_gap(a.parts, b.parts)
        if clearance < -EPS:
            errors.append(dict(code="COLLISION", phase=phase, items=[ka, kb]))
        elif clearance + EPS < gap:
            errors.append(dict(code="GAP", phase=phase, items=[ka, kb], actual_mm=max(clearance, 0),
                               required_mm=gap, deficit_mm=gap - clearance))


def _loads(goal, supports, stored, rules, contact, gap, errors, review):
    # 此入口只支持单个居中上件，不把多个物品分别通过的载荷当成总载荷。
    for base_id in sorted(set(supports.values()) & goal.keys()):
        base = stored[base_id]
        keys = [k for k, parent in supports.items() if parent == base_id]
        if base_id in supports or len(keys) > 1:
            errors.append(dict(code="STACK_STRUCTURE", base=base_id, items=keys))
        weights = [stored[k].weight_g for k in keys]
        used = sum(v for v in weights if v is not None)
        if base.max_load_g is not None and used > base.max_load_g:
            errors.append(dict(code="OVERLOAD", base=base_id, used_g=used, max_g=base.max_load_g))
        info = top_info(base, rules)
        for k in keys:
            child = stored[k]
            if not base.geometry.profile and not base.geometry.surface:
                review.append(dict(code="LOAD_NOT_VERIFIED", item=k, base=base_id))
                continue
            if (info["status"] != "eligible" or not child.weight_g or child.review_status != "confirmed"
                    or is_furniture(child) or child.role != "object"
                    or any(contact[x]["status"] != "CONTACT" for x in (base_id, k))):
                errors.append(dict(code="STACK_NOT_VERIFIED", item=k, base=base_id))
                continue
            foot, top = goal[base_id], goal[k]
            cap = platform_xy(info, foot.center, foot.yaw)
            mx, my = rotate_xy(*contact[k]["centroid_mm"][:2], top.yaw)
            project = rotate_xy(top.center[0]+mx-foot.center[0], top.center[1]+my-foot.center[1], -foot.yaw)
            if not (supported_by(cap, top.parts, max(2., min(gap, 12.)))
                    and within_polygon(contact[base_id]["hull_mm"], [project], 1.)):
                errors.append(dict(code="UNSUPPORTED_EDGE", item=k, base=base_id))


def _clearance(goal, comps, lids, no_stack, supports, errors):
    for k, box in goal.items():
        if k in supports:
            base = supports[k]
            if base not in goal or not goal[base].supports(box):
                errors.append(dict(code="BAD_SUPPORT", item=k, base=base))
            elif base in no_stack:
                errors.append(dict(code="STACK_FORBIDDEN", item=k, base=base))
        elif box.lo[2] > comps[box.comp].shelf_z_bottom + EPS:
            errors.append(dict(code="FLOATING", item=k))
        required = lids[k]
        if not required:
            continue
        available = comps[box.comp].shelf_z_top - box.hi[2]
        obstacle = None
        for other, candidate in goal.items():
            if other == k or not box.overlaps(candidate, (0, 1)):
                continue
            for xy, z0, z1 in candidate.parts:
                if z1 <= box.hi[2] + EPS or z0 - box.hi[2] >= available:
                    continue
                if any(polygon_gap(a, xy) < -EPS for a, _, _ in box.parts):
                    available, obstacle = max(0., z0 - box.hi[2]), other
        if available + EPS < required:
            errors.append(dict(code="CLEARANCE", item=k, obstacle=obstacle, available_mm=available,
                               required_mm=required, deficit_mm=required - available))


def _order(initial, goal, fixed, slots, supports):
    path = search_order(initial, goal, fixed, slots, supports)
    if path is None:
        return {"status": "NO_ORDER_IN_MODEL"}
    steps = [MoveStep(step_no=i, action=op, item_id=k, item_name=k, from_desc="", to_desc="")
             for i, (op, k) in enumerate(path, 1)]
    result = simulate(initial, goal, fixed, supports, steps, slots)
    if result["failures"]:
        raise RuntimeError("对照顺序回放失败")
    return {"status": "SIMULATED_ONLY", "actions": path, "peak": result["buffer_peak"]}


def audit(scene: SceneState, *, gap_mm: float, lid_mm: float, slots: int, search=False) -> dict:
    """按显式参数重新核验已有候选。即使离散检查全过，也只标 PREVIEW。"""
    if scene.space:
        from mars_core.space_replay import verify_space_plan
        _lengths(scene.calibration.scale_mm_per_unit)
        return verify_space_plan(scene, gap_mm=gap_mm, lid_mm=lid_mm, slots=slots)
    if scene.cabinet.units != "mm" or "units" not in scene.cabinet.model_fields_set:
        raise ValueError("柜体必须显式标注 units=mm")
    _lengths(scene.calibration.scale_mm_per_unit)
    return audit_layout(scene.cabinet, scene.items, scene.rules, scene.plan, gap_mm=gap_mm,
                        lid_mm=lid_mm, slots=slots, search=search, calibration_alert=scene.calibration.anisotropy_alert)


def audit_layout(cabinet: CabinetL25Param, original: list[SceneItem], rules: list[PreferenceRule],
                 plan: StoragePlan | None, *, gap_mm: float, lid_mm: float, slots: int,
                 search=False, calibration_alert=False) -> dict:
    """应用与离线检查共用独立毫米复核器；不读取求解器声称的通过状态。"""
    _lengths(gap_mm, zero=True)
    _lengths(lid_mm)
    if type(slots) is not int or slots < 0:
        raise ValueError("暂存件数必须是非负整数")
    if plan is None:
        raise ValueError("没有候选方案")
    comps = _cabinet(cabinet)
    items = _index(original, "item_id")
    stored = {k: item for k, item in items.items() if item.inventory_status == "stored"}
    placed = _index(plan.placements, "item_id")
    errors, review = [], []
    if not stored:
        review.append(dict(code="NO_STORED_ITEMS"))
    if calibration_alert:
        review.append(dict(code="CALIBRATION_ALERT"))
    for c in comps.values():
        if not c.back_wall_observed or c.confidence_warning:
            review.append(dict(code="CHECK_CABINET", comp=c.comp_id))
    fixed, no_stack, lids = _policy(rules, stored, lid_mm, review)
    contact = {k: check_resting_pose(it) for k, it in stored.items()}
    for key, estimate in contact.items():
        if estimate["status"] == "UNSTABLE":
            errors.append(dict(code="UNSTABLE_POSE", item=key, reason=estimate["reason"]))
        elif estimate["status"] == "CHECK":
            review.append(dict(code="VERIFY_SUPPORT", item=key, reason=estimate["reason"]))
    missing = sorted(stored.keys() - placed.keys())
    extra = sorted(placed.keys() - stored.keys())
    if extra or sorted(plan.unplaced_ids) != missing:
        errors.append(dict(code="DESTINATIONS", extra=extra, missing=missing))
    for k in missing:
        required = stored[k].geometry.dims_mm[2] + lids[k]
        tallest = max(c.clear_height_z for c in comps.values())
        errors.append(dict(code="UNPLACED", item=k, min_height_deficit_mm=max(0.0, required - tallest)))

    initial: Layout = {}
    goal: Layout = {}
    supports = {}
    flat = True
    for k, item in stored.items():
        g = item.geometry
        if g.item_id != k or g.comp_id_before not in comps:
            raise ValueError("物品引用了错误的几何或柜格")
        _lengths(*g.dims_mm)
        if not all(isfinite(v) for v in (*g.center_before_mm, g.yaw_deg)):
            raise ValueError("原位坐标或朝向无效")
        comp = comps[g.comp_id_before]
        envelope = envelope_for(item.model_copy(deep=True) if g.surface and not g.surface.envelope else item)
        before = initial[k] = Box.at(comp.comp_id, g.center_before_mm, g.dims_mm, g.yaw_deg, envelope)
        _bounds(k, before, comp, "before", errors)
        if abs(before.lo[2] - comp.shelf_z_bottom) > EPS:
            flat = False
            review.append(dict(code="INITIAL_SUPPORT_UNKNOWN", item=k))
        if k not in placed:
            continue
        p = placed[k]
        if p.comp_id not in comps or not all(isfinite(v) for v in p.center_mm):
            raise ValueError("目标柜格或坐标无效")
        _lengths(*p.dims_mm)
        w, d, h = g.dims_mm
        expected = (d, w, h) if p.rotated_90 else (w, d, h)
        if any(abs(a - b) > EPS for a, b in zip(p.dims_mm, expected)):
            errors.append(dict(code="SIZE_CHANGED", item=k))
        # 按原始尺寸重建实体；不允许篡改后的目标尺寸缩小占位。
        yaw = 90 if p.rotated_90 else 0
        if p.support_level != "top" or (p.yaw_deg is not None and abs((p.yaw_deg-yaw+180) % 360-180) > EPS):
            errors.append(dict(code="INVALID_POSE", item=k))
        after = goal[k] = Box.at(p.comp_id, p.center_mm, g.dims_mm, yaw, envelope)
        _bounds(k, after, comps[p.comp_id], "after", errors)
        if k in fixed and not before.same_pose(after):
            errors.append(dict(code="FIXED_MOVED", item=k))
        if p.fixed_in_place != (k in fixed):
            errors.append(dict(code="FIXED_FLAG", item=k))
        if p.stacked_on is not None:
            supports[k] = p.stacked_on
    _pairs(initial, "before", errors)
    _pairs(goal, "after", errors, gap_mm)
    _clearance(goal, comps, lids, no_stack, supports, errors)
    _loads(goal, supports, stored, rules, contact, gap_mm, errors, review)
    movement = simulate(initial, goal, fixed, supports, plan.move_steps, slots)
    alternative = None
    if search and not errors and flat and len(initial) <= 8:
        alternative = _order(initial, goal, fixed, slots, supports)
    errors.extend(movement["failures"])
    if movement["replay_complete"] and movement["buffer_peak"] != plan.buffer_peak_count:
        errors.append(dict(code="BUFFER_PEAK_MISMATCH", reported=plan.buffer_peak_count))
    access = {}
    for k, item in stored.items():
        if item.geometry.access_frequency == "high":
            access[k] = {
                "before": blockers(k, initial[k], initial),
                "after": blockers(k, goal[k], goal) if not missing and not extra else None,
            }
    return {
        "status": "BLOCKED" if errors else "NEEDS_REVIEW" if review else "PREVIEW",
        "execution_authorized": False, "units": "mm",
        "parameters": {"gap_mm": gap_mm, "lid_mm": lid_mm, "slots": slots},
        "stored": len(stored), "placed": len(goal), "unplaced": missing,
        "failures": errors, "review": review, "resting": contact,
        "steps_completed": movement["actions_completed"], "buffer_peak": movement["buffer_peak"],
        "replay_complete": movement["replay_complete"],
        "alternative": alternative, "frequent_item_blockers": access,
        "not_evaluated": ["grip", "hinge_sweep", "physical_load_test", "mass_distribution", "table_footprint", "physical_trial"],
    }

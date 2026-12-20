"""不调用搜索的开放空间复核。输入为初始实体、候选位和步骤，不读取候选自报分数。"""

from __future__ import annotations

from math import isfinite

from .poly import EPS
from .schemas import PlanRequest
from .space_geometry import CLEARABLE, FLOOR, SpaceModel, separated


def replay_steps(m, final, steps):
    current = dict(m.initial)
    final_access = m.floor_regions(final)
    held, staged, errors, external = set(), {}, [], []
    peak = 0
    completed = 0
    for n, step in enumerate(steps, 1):
        k = step.item_id
        if k not in final or step.step_no != n or k in m.locked:
            errors.append({"code": "INVALID_STEP", "step": n, "item": k})
            break
        if step.action not in ("move_to_buffer", "place_from_buffer", "place_direct") or (
                step.action == "place_from_buffer") != (k in held):
            errors.append({"code": "BUFFER_STATE", "step": n, "item": k})
            break
        if any(p.parent == k for p in current.values()):
            errors.append({"code": "UNLOAD_FIRST", "step": n, "item": k})
            break
        if k in current and m.pull_blocker(current[k], {**current, **staged}):
            errors.append({"code": "PULL_BLOCKED", "step": n, "item": k})
            break
        current.pop(k, None)
        staged.pop(k, None)
        if step.action == "move_to_buffer":
            held.add(k)
            peak = max(peak, len(held))
            if step.staging_center_mm is None:
                external.append(k)
            else:
                po = m.pose(k, FLOOR, step.staging_center_mm, step.staging_yaw_deg or 0)
                if (not m.within(po) or abs(po.bottom) > EPS or m.in_lane(po) or m.in_access(po, final_access)
                        or any(not separated(po, p, m.cfg.gap_mm) for p in (*current.values(), *staged.values()))):
                    errors.append({"code": "BUFFER_OCCUPIED", "step": n, "item": k})
                    break
                staged[k] = po
        else:
            p = final[k]
            if p.parent != FLOOR and (p.parent not in current or current[p.parent] != final[p.parent]):
                errors.append({"code": "MISSING_SUPPORT", "step": n, "item": k})
                break
            if any(not separated(p, other, 0) for other in (*current.values(), *staged.values())):
                errors.append({"code": "OCCUPIED", "step": n, "item": k})
                break
            if m.pull_blocker(p, {**current, **staged}):
                errors.append({"code": "PULL_BLOCKED", "step": n, "item": k})
                break
            if not m.stable_with(current, p):
                errors.append({"code": "TRANSIENT_LOAD", "step": n, "item": k})
                break
            held.discard(k)
            current[k] = p
        # 取走一侧重物后也可能失稳，不能只看放入瞬间。
        if any((b["margin_mm"] or 0) <= .05 for b in m.balance(current).values()):
            errors.append({"code": "TRANSIENT_TIP", "step": n, "item": k})
            break
        completed += 1
    if held or staged:
        errors.append({"code": "BUFFER_NOT_EMPTY", "items": sorted(held)})
    if current != final:
        errors.append({"code": "FINAL_MISMATCH", "items": sorted(
            k for k in set(current) | set(final) if current.get(k) != final.get(k))})
    return {"steps_completed": completed, "peak": peak, "errors": errors, "external": external}


def verify_space_plan(scene, *, gap_mm, lid_mm, slots):
    if not scene.space or not scene.plan:
        raise ValueError("缺少地面或候选方案")
    if type(slots) is not int or slots < 0:
        raise ValueError("暂存件数必须是非负整数")
    cfg = PlanRequest(strategy=scene.plan.strategy, gap_mm=gap_mm, lid_clearance_mm=lid_mm)
    m = SpaceModel(scene, cfg)
    goal, errors = {}, []
    for p in scene.plan.placements:
        k = p.item_id
        if k not in m.items or k in goal or not all(isfinite(x) for x in (*p.center_mm, *p.dims_mm)):
            raise ValueError("目标重复、多余或数值错误")
        yaw = p.yaw_deg if p.yaw_deg is not None else 90 if p.rotated_90 else 0
        w, d, h = m.items[k].geometry.dims_mm
        dims = (d, w, h) if yaw % 180 == 90 else (w, d, h)
        if any(abs(x - y) > EPS for x, y in zip(p.dims_mm, dims)):
            errors.append({"code": "SIZE_CHANGED", "item": k})
        if (p.stacked_on or FLOOR) != p.comp_id or p.fixed_in_place != (k in m.locked):
            errors.append({"code": "STATE_MISMATCH", "item": k})
        goal[k] = m.pose(k, p.comp_id, p.center_mm, yaw, p.support_level)
    if sorted(set(m.items) - set(goal)) != sorted(scene.plan.unplaced_ids):
        errors.append({"code": "DESTINATIONS"})
    initial, _ = m.audit(m.initial, initial=True)
    failures, loads = m.audit(goal)
    errors.extend(failures)
    review = [i for i in initial if i["code"] not in CLEARABLE]
    review.extend({"code": "VERIFY_ITEM", "item": k} for k, it in m.items.items()
                  if it.review_status != "confirmed" or m.foot[k]["status"] not in ("CONTACT", "FIXTURE"))
    review.extend({"code": "VERIFY_WEIGHT", "item": k} for k, b in m.balance(goal).items() if not b["complete"])
    result = None
    if not errors:
        result = replay_steps(m, goal, scene.plan.move_steps)
        errors.extend(result["errors"])
        if result["peak"] > slots:
            errors.append({"code": "BUFFER_CAPACITY", "required": result["peak"]})
        if result["peak"] != scene.plan.buffer_peak_count:
            errors.append({"code": "BUFFER_PEAK_MISMATCH"})
        if result["external"]:
            review.append({"code": "EXTERNAL_STAGING", "items": result["external"]})
    return {"status": "BLOCKED" if errors else "NEEDS_REVIEW" if review else "PREVIEW",
            "execution_authorized": False, "units": "mm", "scope": "open_space",
            "stored": len(m.items), "placed": len(goal), "failures": errors, "review": review,
            "loads_g": loads, "movement": result, "resting": m.foot, "alternative": None,
            "not_evaluated": ["continuous_path", "human_reach", "load_measurement", "physical_trial"]}

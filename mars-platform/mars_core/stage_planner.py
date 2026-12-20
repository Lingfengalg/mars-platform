"""单格/分层容器的有限网格候选。开放空间另走 space_planner，不把家具当待优化摆件。

姿态只绕竖轴转，保留已登记的开盖要求，凸棱柱约束使用物品的真实部件和高度。
CP-SAT 目标仅针对当前离散模型。结果必须另经毫米复核与正面直取回放，不授权实体搬移。
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Literal

from ortools.sat.python import cp_model

from mars_preflight.audit import audit_layout

from .resting import check_resting_pose
from .furnishings import furniture_lock, is_furniture
from .packing import center_stack, constrain_pair, down, profile_pieces, up
from .support import top_info
from .poly import EPS, envelope_for, part_gap, placed_parts
from .schemas import (
    CabinetL25Param,
    CompartmentL25,
    ConstraintCheck,
    MoveStep,
    Placement3D,
    PreferenceRule,
    SceneItem,
    StoragePlan,
)

GRID_MM = 5
PACK_SCHEMA = "poly_parts_v1"


@dataclass
class _PlacedBox:
    item_id: str
    comp_id: str
    x0: float
    x1: float
    y0: float
    y1: float
    z0: float
    z1: float
    no_stack_above: bool
    lid_clearance_mm: float
    rotated_90: bool
    fixed_in_place: bool = False
    stacked_on: str | None = None
    parts: tuple = ()


def _occupied(a: _PlacedBox, b: _PlacedBox) -> bool:
    if a.comp_id != b.comp_id or min(a.z1, b.z1) - max(a.z0, b.z0) <= EPS:
        return False
    return part_gap(a.parts, b.parts) < -EPS


def _active_confirmed_rules(rules: list[PreferenceRule] | None) -> list[PreferenceRule]:
    if not rules:
        return []
    return [r for r in rules if r.source == "USER_CONFIRMED" and r.target_item_id and not r.conflict_note]


def _item_is_fixed(item: SceneItem, confirmed: list[PreferenceRule]) -> bool:
    if not item.movable or item.role == "obstacle" or furniture_lock(item):
        return True
    return any(r.target_item_id == item.item_id and r.constraint_type == "IMMOBILE" for r in confirmed)


def _needs_lid_clearance(item: SceneItem, default_clearance: float, confirmed: list[PreferenceRule]) -> float:
    req = 0.0
    op = str(item.attributes.movable_or_open_direction.value or "")
    if op == "向上开盖":
        req = default_clearance
    for r in confirmed:
        if r.target_item_id == item.item_id and r.constraint_type == "LID_CLEARANCE" and r.value_mm:
            req = max(req, float(r.value_mm))
    return req


def _forbids_stack_above(item: SceneItem, confirmed: list[PreferenceRule]) -> bool:
    if top_info(item, confirmed)["status"] != "eligible":
        return True
    if any(r.target_item_id == item.item_id and r.constraint_type == "NO_STACK_ABOVE" for r in confirmed):
        return True
    op = str(item.attributes.movable_or_open_direction.value or "")
    if op == "向上开盖":
        return True
    ori = str(item.attributes.orientation_constraint.value or "")
    if "必须直立" in ori and str(item.attributes.shape.value or "") == "圆柱":
        return True
    return False


def _before_box(item: SceneItem, comp_map: dict[str, CompartmentL25], default_comp: CompartmentL25) -> _PlacedBox:
    comp = comp_map[item.geometry.comp_id_before]
    w, d, h = item.geometry.dims_mm
    cx, cy, cz = item.geometry.center_before_mm
    x0, y0, z0 = cx - 0.5 * w, cy - 0.5 * d, cz - 0.5 * h
    return _PlacedBox(
        item_id=item.item_id,
        comp_id=comp.comp_id,
        x0=x0,
        x1=x0 + w,
        y0=y0,
        y1=y0 + d,
        z0=z0,
        z1=z0 + h,
        no_stack_above=True,
        lid_clearance_mm=0.0,
        rotated_90=False,
        fixed_in_place=not item.movable,
        parts=placed_parts(envelope_for(item), item.geometry.center_before_mm, item.geometry.yaw_deg),
    )


def _solve_cpsat(
    cabinet: CabinetL25Param,
    stored_items: list[SceneItem],
    confirmed_rules: list[PreferenceRule],
    strategy: str,
    lid_clearance_mm: float,
    gap_mm: float,
) -> tuple[list[_PlacedBox], list[str], str]:
    """构建 OR-Tools CP-SAT 有限网格三维收纳模型；未覆盖任意角度与连续平移。"""
    n = len(stored_items)
    comps = sorted(cabinet.compartments, key=lambda c: c.shelf_z_bottom)
    n_c = len(comps)
    if n == 0 or n_c == 0:
        return [], [], "OR-Tools CP-SAT"

    comp_idx_by_id = {c.comp_id: idx for idx, c in enumerate(comps)}
    comp_map = {c.comp_id: c for c in comps}

    G = GRID_MM
    max_W = max(int(math.floor(c.inner_width_x / G)) for c in comps)
    max_D = max(int(math.floor(c.inner_depth_y / G)) for c in comps)

    model = cp_model.CpModel()

    fixed_flags = [_item_is_fixed(it, confirmed_rules) for it in stored_items]
    req_lids = [_needs_lid_clearance(it, lid_clearance_mm, confirmed_rules) for it in stored_items]
    no_stacks = [_forbids_stack_above(it, confirmed_rules) for it in stored_items]
    caps = [top_info(it, confirmed_rules) for it in stored_items]
    feet = [check_resting_pose(it) for it in stored_items]
    solids = [profile_pieces(it, G, fixed_flags[i], req_lids[i]) for i, it in enumerate(stored_items)]

    # Per-item decision variables
    placed_var = [model.NewBoolVar(f"placed_{i}") for i in range(n)]
    in_c = [[model.NewBoolVar(f"in_{i}_{c}") for c in range(n_c)] for i in range(n)]
    rot = [model.NewBoolVar(f"rot_{i}") for i in range(n)]
    x0 = [model.NewIntVar(0, max_W, f"x0_{i}") for i in range(n)]
    y0 = [model.NewIntVar(0, max_D, f"y0_{i}") for i in range(n)]
    # 仅用于目标函数的深度代价；几何约束不把外尺寸或层高量化到位置网格。
    spans = [(math.ceil(it.geometry.dims_mm[0]/G), math.ceil(it.geometry.dims_mm[1]/G))
             for it in stored_items]
    max_span = max(max(w, d) for w, d in spans)
    depth_cost = [d + (w-d)*rot[i] for i, (w, d) in enumerate(spans)]
    on_floor = [model.NewBoolVar(f"floor_{i}") for i in range(n)]
    on_item: dict[tuple[int, int], cp_model.IntVar] = {}

    lift = [[] for _ in stored_items]  # 每件真实离板高度的上下界，以承托关系选择

    weight_rank_map = {"heavy": 2, "medium": 1, "light": 0}
    allow_stack_global = strategy in ("compact", "balanced")

    for i, it in enumerate(stored_items):
        w_mm, d_mm, h_mm = it.geometry.dims_mm
        # Compartment selection matches placed_var[i]
        model.Add(sum(in_c[i]) == placed_var[i])

        # Fixed immobile items MUST be placed and locked strictly at their original location
        if fixed_flags[i]:
            bb = _before_box(it, comp_map, comps[0])
            c_obj = comp_map[bb.comp_id]
            if (abs(bb.z0 - c_obj.shelf_z_bottom) > 1e-6 or it.geometry.yaw_deg % 360 != 0
                    or min(bb.x0, bb.y0) < -1e-6 or bb.x1 > c_obj.inner_width_x + 1e-6
                    or bb.y1 > c_obj.inner_depth_y + 1e-6 or bb.z1 + req_lids[i] > c_obj.shelf_z_top + 1e-6):
                return [], [obj.item_id for obj in stored_items], f"CP-SAT 固定件原位不支持或越界：{it.item_id}"
            # 整格锚点 + profile_pieces 中的毫米余量，原位、避让和交付坐标一致。
            fx, fy = math.floor(bb.x0 / G), math.floor(bb.y0 / G)
            model.Add(placed_var[i] == 1)
            model.Add(rot[i] == 0)
            model.Add(on_floor[i] == 1)

            c_idx = comp_idx_by_id[bb.comp_id]
            for c in range(n_c):
                model.Add(in_c[i][c] == (1 if c == c_idx else 0))

            model.Add(x0[i] == fx)
            model.Add(y0[i] == fy)
            continue

        # 等宽深但轮廓不对称的物件仍需允许转向。
        if w_mm == d_mm and (it.geometry.profile in {"can", "cylinder"}
                             or not it.geometry.profile and not it.geometry.surface):
            model.Add(rot[i] == 0)

        for c, comp in enumerate(comps):
            if h_mm + req_lids[i] > comp.clear_height_z + EPS:
                model.Add(in_c[i][c] == 0)
                continue
            for w, d, mode in ((w_mm, d_mm, rot[i].Not()), (d_mm, w_mm, rot[i])):
                x_max = math.floor((comp.inner_width_x - w + EPS)/G)
                y_max = math.floor((comp.inner_depth_y - d + EPS)/G)
                if min(x_max, y_max) < 0:
                    model.AddBoolOr([in_c[i][c].Not(), mode.Not()])
                    continue
                model.Add(x0[i] <= x_max).OnlyEnforceIf([in_c[i][c], mode])
                model.Add(y0[i] <= y_max).OnlyEnforceIf([in_c[i][c], mode])

    # Stacking support relations (i stacked directly on j)
    for i in range(n):
        if fixed_flags[i]:
            continue
        support_vars = [on_floor[i]]
        child = stored_items[i]
        if (allow_stack_global and child.weight_g and child.review_status == "confirmed"
                and feet[i]["status"] == "CONTACT" and child.role == "object" and not is_furniture(child)
                and (strategy == "compact" or child.geometry.weight_class == "light")):
            for j in range(n):
                if (i == j or no_stacks[j] or req_lids[j] > 0 or fixed_flags[j]
                        or feet[j]["status"] != "CONTACT" or child.weight_g > (stored_items[j].max_load_g or 0)):
                    continue
                # Never stack a heavier item on a lighter item
                if weight_rank_map[stored_items[i].geometry.weight_class] > weight_rank_map[stored_items[j].geometry.weight_class]:
                    continue
                sv = model.NewBoolVar(f"on_{i}_{j}")
                on_item[(i, j)] = sv
                support_vars.append(sv)
                # j must be placed & sit on floor (max 2-high stack for dorm stability)
                model.AddImplication(sv, placed_var[j])
                model.AddImplication(sv, on_floor[j])
                base_height = stored_items[j].geometry.dims_mm[2]
                required = base_height + child.geometry.dims_mm[2] + req_lids[i]
                for c, comp in enumerate(comps):
                    model.Add(in_c[i][c] == in_c[j][c]).OnlyEnforceIf(sv)
                    if required > comp.clear_height_z + EPS:
                        model.Add(in_c[i][c] == 0).OnlyEnforceIf(sv)
                lift[i].append((down(base_height), up(base_height), sv))
                center_stack(model, sv, i, j, stored_items, caps, feet, x0, y0, rot, G, gap_mm)
        model.Add(sum(support_vars) == placed_var[i])

    # 小容器内只建模一个居中上件。多件同台及分层载荷走开放空间的承托链模型。
    for j in range(n):
        dependents = [sv for (_, base), sv in on_item.items() if base == j]
        if dependents:
            model.Add(sum(dependents) <= 1)

    for i in range(n):
        for j in range(i + 1, n):
            same_c_lits = []
            for c in range(n_c):
                sc = model.NewBoolVar(f"same_{i}_{j}_{c}")
                model.AddBoolAnd([in_c[i][c], in_c[j][c]]).OnlyEnforceIf(sc)
                model.AddBoolOr([in_c[i][c].Not(), in_c[j][c].Not()]).OnlyEnforceIf(sc.Not())
                same_c_lits.append(sc)
            both_same = model.NewBoolVar(f"both_{i}_{j}")
            model.AddMaxEquality(both_same, same_c_lits)

            exemptions = [both_same.Not()]
            for pair in ((i, j), (j, i)):
                if pair in on_item:
                    exemptions.append(on_item[pair])
            constrain_pair(model, i, j, solids, x0, y0, rot, lift, G, gap_mm, exemptions)

    # Objective function (integer minimization)
    obj_terms: list[cp_model.LinearExpr] = []
    for i, it in enumerate(stored_items):
        # 1. Strongly maximize placed item count
        obj_terms.append((1 - placed_var[i]) * (1 + n * (200 * (max_W + max_D + max_span) + 2000 * n_c + 400)))
        if fixed_flags[i]:
            continue

        # 2. Check confirmed user preference rules targeting item i
        pref_front_rule = any(r.target_item_id == it.item_id and r.constraint_type == "PREFER_FRONT" for r in confirmed_rules)
        pref_bot_rule = any(r.target_item_id == it.item_id and r.constraint_type == "PREFER_BOTTOM" for r in confirmed_rules)
        pref_top_rule = any(r.target_item_id == it.item_id and r.constraint_type == "PREFER_TOP_COMP" for r in confirmed_rules)

        # Compartment vertical preference (lower = 0, upper = n_c - 1)
        for c in range(n_c):
            if pref_bot_rule:
                obj_terms.append(in_c[i][c] * (c * 1400))
            elif pref_top_rule:
                obj_terms.append(in_c[i][c] * ((n_c - 1 - c) * 1400))
            elif it.geometry.weight_class == "heavy":
                obj_terms.append(in_c[i][c] * (c * 900))
            elif strategy == "easy_access" and it.geometry.weight_class == "light" and it.geometry.access_frequency == "high":
                obj_terms.append(in_c[i][c] * ((n_c - 1 - c) * 260))

        # Stacking cost
        stack_pen = 60 if strategy == "compact" else 320
        obj_terms.append((1 - on_floor[i]) * stack_pen)

        # Horizontal / depth ergonomics
        is_high = it.geometry.access_frequency == "high" or pref_front_rule
        is_low = it.geometry.access_frequency == "low" and not pref_front_rule
        has_lid = req_lids[i] > 0

        if pref_front_rule:
            obj_terms.append(y0[i] * 80 + x0[i] * 4)
        elif strategy == "compact":
            # Push toward back-left to maximize open front staging room
            obj_terms.append((max_D - (y0[i] + depth_cost[i])) * 12 + x0[i] * 8 + rot[i] * 3)
        elif strategy == "easy_access":
            yw = 48 if (is_high or has_lid) else 14
            obj_terms.append(y0[i] * yw + x0[i] * 5 + rot[i] * 6)
        else:
            # balanced
            if is_high or has_lid:
                obj_terms.append(y0[i] * 38 + x0[i] * 4)
            elif is_low:
                obj_terms.append((max_D - (y0[i] + depth_cost[i])) * 22 + x0[i] * 4)
            else:
                obj_terms.append(y0[i] * 12 + x0[i] * 5)
        obj_terms.append(rot[i] * 4)

    model.Minimize(sum(obj_terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 2.0
    solver.parameters.num_search_workers = 4
    status = solver.Solve(model)

    status_name = solver.StatusName(status)
    placed_out: list[_PlacedBox] = []
    unplaced_out: list[str] = []

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return [], [it.item_id for it in stored_items], f"OR-Tools CP-SAT ({status_name})"

    for i, it in enumerate(stored_items):
        if solver.Value(placed_var[i]) == 0:
            unplaced_out.append(it.item_id)
            continue
        if fixed_flags[i]:
            bb = _before_box(it, comp_map, comps[0])
            bb.fixed_in_place = True
            bb.lid_clearance_mm = req_lids[i]
            placed_out.append(bb)
            continue
        c_idx = next(c for c in range(n_c) if solver.Value(in_c[i][c]) == 1)
        comp = comps[c_idx]
        is_rot = bool(solver.Value(rot[i]))
        w_mm, d_mm, h_mm = it.geometry.dims_mm
        eff_w, eff_d = (d_mm, w_mm) if is_rot else (w_mm, d_mm)

        bx0 = float(solver.Value(x0[i]) * G)
        by0 = float(solver.Value(y0[i]) * G)
        bz0 = comp.shelf_z_bottom

        stacked_on_id: str | None = None
        for j in range(n):
            if (i, j) in on_item and solver.Value(on_item[(i, j)]) == 1:
                stacked_on_id = stored_items[j].item_id
                # Rest accurately on top of j's true mm height
                bz0 = comp.shelf_z_bottom + stored_items[j].geometry.dims_mm[2]
                break

        placed_out.append(
            _PlacedBox(
                item_id=it.item_id,
                comp_id=comp.comp_id,
                x0=bx0,
                x1=bx0 + eff_w,
                y0=by0,
                y1=by0 + eff_d,
                z0=bz0,
                z1=bz0 + h_mm,
                no_stack_above=no_stacks[i],
                lid_clearance_mm=req_lids[i],
                rotated_90=is_rot,
                fixed_in_place=fixed_flags[i],
                stacked_on=stacked_on_id,
                parts=placed_parts(envelope_for(it), (bx0 + eff_w/2, by0 + eff_d/2, bz0 + h_mm/2),
                                   90 if is_rot else 0),
            )
        )

    backend_tag = f"OR-Tools CP-SAT · 凸棱柱 / {G} mm 网格 ({'最优解' if status == cp_model.OPTIMAL else '可行解'})"
    return placed_out, unplaced_out, backend_tag


def _pos_desc(pb: _PlacedBox, comp: CompartmentL25) -> str:
    cx = 0.5 * (pb.x0 + pb.x1)
    cy = 0.5 * (pb.y0 + pb.y1)
    lr = "左侧" if cx < comp.inner_width_x * 0.4 else ("右侧" if cx > comp.inner_width_x * 0.6 else "中部")
    fb = "前排易取位" if cy <= comp.inner_depth_y * 0.55 else "靠后稳放位"
    return f"{comp.label}{lr}{fb}"


def _build_running_buffers_steps(
    placed: list[_PlacedBox],
    item_map: dict[str, SceneItem],
    comp_map: dict[str, CompartmentL25],
    default_comp: CompartmentL25,
) -> tuple[list[MoveStep], list[str], int]:
    """
    Running Buffers 搬移步骤规划器：
    比较每件物品整理前/后占格，如果目标位被未搬动物品占住，则自动规划先将挡路物品移出至“桌面临时缓冲区”，
    待目标腾空后再顺序放回。仅产生离散候选，需另作直取顺序和承重复核。
    """
    after_map = {pb.item_id: pb for pb in placed}
    before_map = {pb.item_id: _before_box(item_map[pb.item_id], comp_map, default_comp) for pb in placed}

    steps_struct: list[MoveStep] = []
    done: set[str] = set()
    moving: list[str] = []

    for pb in placed:
        it = item_map[pb.item_id]
        nm = str(it.attributes.name.value or pb.item_id)
        b0 = before_map[pb.item_id]
        dist = math.hypot(
            0.5 * (pb.x0 + pb.x1) - 0.5 * (b0.x0 + b0.x1),
            0.5 * (pb.y0 + pb.y1) - 0.5 * (b0.y0 + b0.y1),
        )
        same_place = (pb.comp_id == b0.comp_id and dist < 1e-6 and abs(pb.z0 - b0.z0) < 1e-6
                      and not pb.rotated_90 and it.geometry.yaw_deg % 360 == 0)
        if pb.fixed_in_place or same_place:
            done.add(pb.item_id)
            if pb.fixed_in_place:
                steps_struct.append(
                    MoveStep(
                        step_no=len(steps_struct) + 1,
                        action="keep_fixed",
                        item_id=pb.item_id,
                        item_name=nm,
                        from_desc=_pos_desc(b0, comp_map[b0.comp_id]),
                        to_desc=_pos_desc(pb, comp_map[pb.comp_id]),
                        reason="已锁定为固定不可移动物品，其余物品自动避让其空间",
                    )
                )
        else:
            moving.append(pb.item_id)

    # Current physical occupancy in the cabinet
    occ: dict[str, _PlacedBox] = {iid: before_map[iid] for iid in after_map}
    in_buffer: set[str] = set()
    buffer_peak = 0

    def _can_place(iid: str) -> bool:
        pb = after_map[iid]
        # If stacked on base, base must already be placed at its final spot
        if pb.stacked_on and pb.stacked_on not in done:
            return False
        for oid, obox in occ.items():
            if oid == iid:
                continue
            if _occupied(pb, obox):
                return False
        return True

    guard = len(moving) * 4 + 10
    while len(done) < len(placed) and guard > 0:
        guard -= 1
        # Prefer placing items from buffer first to keep buffer peak small
        candidates = [iid for iid in moving if iid not in done and iid in in_buffer and _can_place(iid)]
        if not candidates:
            candidates = [iid for iid in moving if iid not in done and iid not in in_buffer and _can_place(iid)]

        if candidates:
            iid = candidates[0]
            pb = after_map[iid]
            it = item_map[iid]
            nm = str(it.attributes.name.value or iid)
            comp = comp_map[pb.comp_id]
            dest = _pos_desc(pb, comp)
            if pb.stacked_on and pb.stacked_on in item_map:
                base_nm = str(item_map[pb.stacked_on].attributes.name.value or pb.stacked_on)
                dest = f"{comp.label}「{base_nm}」顶部"
            extras = []
            if pb.rotated_90:
                extras.append("水平旋转 90°")
            if pb.lid_clearance_mm > 0:
                extras.append(f"预留 {int(pb.lid_clearance_mm)} mm 开盖净空")
            reason = "，".join(extras) if extras else "目标位已空出，可直接归位"

            if iid in in_buffer:
                in_buffer.remove(iid)
                steps_struct.append(
                    MoveStep(
                        step_no=len(steps_struct) + 1,
                        action="place_from_buffer",
                        item_id=iid,
                        item_name=nm,
                        from_desc="桌面临时缓冲区",
                        to_desc=dest,
                        reason=reason,
                    )
                )
            else:
                b0 = before_map[iid]
                steps_struct.append(
                    MoveStep(
                        step_no=len(steps_struct) + 1,
                        action="place_direct",
                        item_id=iid,
                        item_name=nm,
                        from_desc=_pos_desc(b0, comp_map[b0.comp_id]),
                        to_desc=dest,
                        reason=reason,
                    )
                )
            occ[iid] = pb
            done.add(iid)
            continue

        # Deadlock / swap cycle: evict the unmoved movable item blocking the most target destinations
        unmoved_in_cab = [iid for iid in moving if iid not in done and iid not in in_buffer]
        if not unmoved_in_cab:
            break

        def _block_score(cand_id: str) -> int:
            cbox = occ[cand_id]
            return sum(
                1 for other in moving if other not in done and other != cand_id and _occupied(after_map[other], cbox)
            )

        evict_id = max(unmoved_in_cab, key=_block_score)
        it = item_map[evict_id]
        nm = str(it.attributes.name.value or evict_id)
        b0 = before_map[evict_id]
        del occ[evict_id]
        in_buffer.add(evict_id)
        buffer_peak = max(buffer_peak, len(in_buffer))
        steps_struct.append(
            MoveStep(
                step_no=len(steps_struct) + 1,
                action="move_to_buffer",
                item_id=evict_id,
                item_name=nm,
                from_desc=_pos_desc(b0, comp_map[b0.comp_id]),
                to_desc="桌面临时缓冲区",
                reason="先暂存至临时缓冲区，腾出柜内目标位置避免互挡",
            )
        )

    # Plain Chinese step strings for backwards compatibility + crisp display
    text_steps: list[str] = []
    for st in steps_struct:
        if st.action == "keep_fixed":
            text_steps.append(f"{st.step_no}. 【锁定不动】「{st.item_name}」保持在{st.from_desc}（{st.reason}）。")
        elif st.action == "move_to_buffer":
            text_steps.append(f"{st.step_no}. 【暂存缓冲区】先将「{st.item_name}」从{st.from_desc}移至桌面临时缓冲区（{st.reason}）。")
        elif st.action == "place_from_buffer":
            text_steps.append(f"{st.step_no}. 【缓冲区归位】将「{st.item_name}」从临时缓冲区放至{st.to_desc}（{st.reason}）。")
        else:
            text_steps.append(f"{st.step_no}. 【直接归位】将「{st.item_name}」移至{st.to_desc}（{st.reason}）。")

    if in_buffer or len(done) != len(placed):
        return [], ["搬移未能闭合，暂不提供步骤。"], buffer_peak
    if not text_steps:
        text_steps.append("1. 当前在库物品均已处于合理位置，无需调整。")

    return steps_struct, text_steps, buffer_peak


def compute_storage_plan(
    cabinet: CabinetL25Param,
    items: list[SceneItem],
    strategy: Literal["balanced", "compact", "easy_access"] = "balanced",
    lid_clearance_mm: float = 65.0,
    gap_mm: float = 12.0,
    rules: list[PreferenceRule] | None = None,
) -> StoragePlan:
    t0 = time.perf_counter()
    if (not math.isfinite(gap_mm) or gap_mm < 0 or not math.isfinite(lid_clearance_mm)
            or lid_clearance_mm <= 0 or not cabinet.compartments):
        raise ValueError("规划参数无效或没有柜格")
    stored_items = [it for it in items if it.inventory_status == "stored"]
    confirmed_rules = _active_confirmed_rules(rules)
    item_map = {it.item_id: it for it in stored_items}
    comp_map = {c.comp_id: c for c in cabinet.compartments}
    if (len(comp_map) != len(cabinet.compartments) or len(item_map) != len(stored_items)
            or any(it.geometry.comp_id_before not in comp_map or it.item_id != it.geometry.item_id for it in stored_items)):
        raise ValueError("物品 ID、柜格引用或唯一性无效")
    default_comp = cabinet.compartments[0]

    # 窄边竖物、球体或靠电线站立等不能仅靠一张包络底面通过。
    # 整体停止，而不是从求解输入中抹去障碍物再给出一份看似成功的排布。
    unstable = [it.item_id for it in stored_items if check_resting_pose(it)["status"] == "UNSTABLE"]
    if unstable:
        placed, unplaced, backend_tag = [], list(item_map), "落板支撑未通过，未调用 CP-SAT"
    else:
        placed, unplaced, backend_tag = _solve_cpsat(
            cabinet, stored_items, confirmed_rules, strategy, lid_clearance_mm, gap_mm
        )
    solve_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    # 独立碰撞检验
    collisions = 0
    for i in range(len(placed)):
        for j in range(i + 1, len(placed)):
            if _occupied(placed[i], placed[j]):
                collisions += 1

    # 检查物理约束达标情况
    height_ok = not unplaced and all(
        pb.z1 + pb.lid_clearance_mm <= comp_map[pb.comp_id].shelf_z_top + 1e-6
        for pb in placed
    )
    no_stack_ok = True
    for pb in placed:
        if pb.stacked_on:
            base_it = item_map.get(pb.stacked_on)
            if base_it and _forbids_stack_above(base_it, confirmed_rules):
                no_stack_ok = False
    fixed_items = [it for it in stored_items if _item_is_fixed(it, confirmed_rules)]
    pb_map = {pb.item_id: pb for pb in placed}
    fixed_ok = all(it.item_id in pb_map and pb_map[it.item_id].fixed_in_place for it in fixed_items)

    total_shelf_vol = sum(c.inner_width_x * c.inner_depth_y * c.clear_height_z for c in cabinet.compartments)
    volumes = {k: envelope_for(it).volume_mm3 for k, it in item_map.items()}
    used_vol = sum(volumes[pb.item_id] for pb in placed)
    util_pct = round(used_vol / max(total_shelf_vol, 1.0) * 100.0, 1)

    def _front_ratio_before() -> float:
        high_items = [
            it for it in stored_items
            if it.geometry.access_frequency == "high"
            or any(r.target_item_id == it.item_id and r.constraint_type == "PREFER_FRONT" for r in confirmed_rules)
        ]
        if not high_items:
            high_items = stored_items
        if not high_items:
            return 100.0
        good = sum(
            1 for it in high_items
            if it.geometry.center_before_mm[1] <= comp_map.get(it.geometry.comp_id_before, default_comp).inner_depth_y * 0.55
        )
        return round(good / len(high_items) * 100.0, 1)

    def _front_ratio_after() -> float:
        high_items = [
            it for it in stored_items
            if it.geometry.access_frequency == "high"
            or any(r.target_item_id == it.item_id and r.constraint_type == "PREFER_FRONT" for r in confirmed_rules)
        ]
        if not high_items:
            high_items = stored_items
        if not high_items:
            return 100.0
        good = 0
        for it in high_items:
            pb = pb_map.get(it.item_id)
            if pb and 0.5 * (pb.y0 + pb.y1) <= comp_map[pb.comp_id].inner_depth_y * 0.55:
                good += 1
        return round(good / len(high_items) * 100.0, 1)

    def _lid_clear_before() -> float:
        lid_items = [it for it in stored_items if _needs_lid_clearance(it, lid_clearance_mm, confirmed_rules) > 0]
        if not lid_items:
            return 100.0
        ok = 0
        for it in lid_items:
            comp = comp_map.get(it.geometry.comp_id_before, default_comp)
            req = _needs_lid_clearance(it, lid_clearance_mm, confirmed_rules)
            z_top = it.geometry.center_before_mm[2] + 0.5 * it.geometry.dims_mm[2]
            if z_top + req <= comp.shelf_z_top + 1e-6:
                ok += 1
        return round(ok / len(lid_items) * 100.0, 1)

    def _lid_clear_after() -> float:
        lid_pbs = [pb for pb in placed if pb.lid_clearance_mm > 0]
        if not lid_pbs:
            return 0.0 if any(_needs_lid_clearance(it, lid_clearance_mm, confirmed_rules) for it in stored_items) else 100.0
        ok = sum(1 for pb in lid_pbs if pb.z1 + pb.lid_clearance_mm <= comp_map[pb.comp_id].shelf_z_top + 1e-6)
        total = sum(_needs_lid_clearance(it, lid_clearance_mm, confirmed_rules) > 0 for it in stored_items)
        return round(ok / total * 100.0, 1)

    move_steps, text_steps, buffer_peak = _build_running_buffers_steps(placed, item_map, comp_map, default_comp)

    placements_out: list[Placement3D] = []
    for pb in placed:
        comp = comp_map[pb.comp_id]
        cx = 0.5 * (pb.x0 + pb.x1)
        cy = 0.5 * (pb.y0 + pb.y1)
        cz = 0.5 * (pb.z0 + pb.z1)
        zone = "front" if cy <= comp.inner_depth_y * 0.55 else "back"
        placements_out.append(
            Placement3D(
                item_id=pb.item_id,
                comp_id=pb.comp_id,
                center_mm=(cx, cy, cz),
                dims_mm=(pb.x1 - pb.x0, pb.y1 - pb.y0, pb.z1 - pb.z0),
                rotated_90=pb.rotated_90,
                fixed_in_place=pb.fixed_in_place,
                lid_clearance_mm=pb.lid_clearance_mm,
                zone=zone,  # type: ignore[arg-type]
                stacked_on=pb.stacked_on,
                move_instruction=_pos_desc(pb, comp),
            )
        )

    checks = [
        ConstraintCheck(name="三维零碰撞校验", passed=(collisions == 0), detail=f"检测到 {collisions} 处空间重叠"),
        ConstraintCheck(
            name="层板净高与开盖净空",
            passed=height_ok,
            detail=f"所有向上开盖/指定留空物品均满足顶部净空（默认 ≥{int(lid_clearance_mm)} mm）" if height_ok else "存在未放置或超过净空的物品",
        ),
        ConstraintCheck(
            name="上方禁叠（no_stack_above）",
            passed=no_stack_ok,
            detail="未在禁叠/开盖/敞口物品上叠放" if no_stack_ok else "检测到违规叠放",
        ),
        ConstraintCheck(
            name="固定不可动物品锁位",
            passed=fixed_ok,
            detail=(
                f"{len(fixed_items)} 件固定物品严格锁定原位并参与防撞计算"
                if fixed_items
                else "当前场景无固定锁定物品"
            ),
        ),
        ConstraintCheck(
            name="落板姿态与锁轴",
            passed=not unstable,
            detail="保持落板姿态，仅沿层板转向；实际重心与承重仍需核对" if not unstable else "存在不可靠支撑，先调整放置姿势",
        ),
        ConstraintCheck(
            name="全部在库物品装入率",
            passed=(len(unplaced) == 0),
            detail=f"成功排布 {len(placed)}/{len(stored_items)} 件在库物品"
            + (f"（含 {len(confirmed_rules)} 条已确认用户规则）" if confirmed_rules else ""),
        ),
    ]

    plan = StoragePlan(
        gap_mm=gap_mm, lid_clearance_mm=lid_clearance_mm,
        strategy=strategy,
        solver_backend=backend_tag,
        solve_time_ms=solve_ms,
        buffer_peak_count=buffer_peak,
        placements=placements_out,
        unplaced_ids=unplaced,
        collision_count=collisions,
        constraint_checks=checks,
        utilization_before_pct=round(100 * sum(volumes.values()) / max(total_shelf_vol, 1), 1),
        utilization_after_pct=util_pct,
        front_access_before_pct=_front_ratio_before(),
        front_access_after_pct=_front_ratio_after(),
        lid_clear_before_pct=_lid_clear_before(),
        lid_clear_after_pct=_lid_clear_after(),
        move_steps=move_steps,
        steps=text_steps,
    )

    def check(search=False):
        return audit_layout(cabinet, items, rules or [], plan, gap_mm=gap_mm, lid_mm=lid_clearance_mm,
                            slots=2, search=search)

    # 先保留快速启发式；若前向通道或终态有反例，在小型场景内搜索并重新独立回放。
    report = check()
    if report["failures"] and not unplaced:
        candidate = check(search=True)["alternative"]
        if candidate and candidate["status"] == "SIMULATED_ONLY":
            descriptions = {"move_to_buffer": "暂存", "place_direct": "直取后放入", "place_from_buffer": "从暂存区放回"}
            plan.move_steps, plan.steps = [], []
            for i, (op, key) in enumerate(candidate["actions"], 1):
                name = str(item_map[key].attributes.name.value or key)
                dest = "暂存区" if op == "move_to_buffer" else _pos_desc(pb_map[key], comp_map[pb_map[key].comp_id])
                plan.move_steps.append(MoveStep(
                    step_no=i, action=op, item_id=key, item_name=name, from_desc="暂存区" if op == "place_from_buffer" else "原位",
                    to_desc=dest, reason="正面直取模型回放",
                ))
                plan.steps.append(f"{i}. {descriptions[op]}「{name}」至{dest}")
            plan.buffer_peak_count = candidate["peak"]
            report = check()
    report["engine_schema"] = PACK_SCHEMA
    report["envelopes"] = {k: envelope_for(it).model_dump(mode="json") for k, it in item_map.items()}
    report["support"] = {k: {**top_info(it, confirmed_rules),
                             "clearance_mm": _needs_lid_clearance(it, lid_clearance_mm, confirmed_rules)}
                         for k, it in item_map.items()}
    for p in placements_out:
        if p.stacked_on:
            report["support"][p.stacked_on]["used_g"] += item_map[p.item_id].weight_g or 0
    plan.audit = report
    if report["status"] == "BLOCKED":
        plan.move_steps = []
        plan.steps = ["复核未通过，不提供搬移步骤。"]
    return plan

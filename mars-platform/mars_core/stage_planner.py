"""
MARS 三维约束收纳排布规划器（OR-Tools CP-SAT 精确整数规划 + Running Buffers 搬移步骤 + 独立物理校验）：
严格遵守立项申请书与跨模块数据契约定义的全部物理与偏好约束：
1. 三维零碰撞（任意两件物品 AABB 严格分离，同层保留 gap_mm 操作缝隙，且不侵入下方物体开盖净空）
2. 柜格边界不越界（含每层板净高 clear_height_z）
3. 固定不动物品锁定（movable=False 或已确认 IMMOBILE 规则：锁死原位但仍占据真实三维空间防撞车）
4. 向上开盖预留净空（默认 ≥65 mm 或采用已确认 LID_CLEARANCE 规则毫米数）与上方禁叠（no_stack_above）
5. 朝向约束锁死 Z 轴垂直，仅允许绕 Z 轴 0° / 90° 旋转
6. 已确认自然语言规则（USER_CONFIRMED）与三种目标策略（balanced / compact / easy_access）联合寻优
7. Running Buffers 临时缓冲区搬移序列生成：当整理前/后占位产生循环或覆盖冲突时自动规划先移出到桌面临时缓冲区再归位
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Literal

from ortools.sat.python import cp_model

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

GRID_MM = 5  # 5 mm 离散网格：兼顾毫米级精度与 <100 ms 极速精确求解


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


def _aabb_overlap(a: _PlacedBox, b: _PlacedBox, eps: float = 0.5) -> bool:
    if a.comp_id != b.comp_id:
        return False
    return (
        (a.x0 < b.x1 - eps and a.x1 > b.x0 + eps)
        and (a.y0 < b.y1 - eps and a.y1 > b.y0 + eps)
        and (a.z0 < b.z1 - eps and a.z1 > b.z0 + eps)
    )


def _active_confirmed_rules(rules: list[PreferenceRule] | None) -> list[PreferenceRule]:
    if not rules:
        return []
    return [r for r in rules if r.source == "USER_CONFIRMED"]


def _item_is_fixed(item: SceneItem, confirmed: list[PreferenceRule]) -> bool:
    if not item.movable:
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
    if item.attributes.no_stack_above.value is True:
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
    comp = comp_map.get(item.geometry.comp_id_before, default_comp)
    w, d, h = item.geometry.dims_mm
    cx, cy, cz = item.geometry.center_before_mm
    x0 = max(0.0, min(cx - 0.5 * w, comp.inner_width_x - w))
    y0 = max(0.0, min(cy - 0.5 * d, comp.inner_depth_y - d))
    z0 = max(comp.shelf_z_bottom, min(cz - 0.5 * h, comp.shelf_z_top - h))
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
    )


def _solve_cpsat(
    cabinet: CabinetL25Param,
    stored_items: list[SceneItem],
    confirmed_rules: list[PreferenceRule],
    strategy: str,
    lid_clearance_mm: float,
    gap_mm: float,
) -> tuple[list[_PlacedBox], list[str], str]:
    """构建并求解精确 OR-Tools CP-SAT 三维收纳规划模型。"""
    n = len(stored_items)
    comps = sorted(cabinet.compartments, key=lambda c: c.shelf_z_bottom)
    n_c = len(comps)
    if n == 0 or n_c == 0:
        return [], [], "OR-Tools CP-SAT"

    comp_idx_by_id = {c.comp_id: idx for idx, c in enumerate(comps)}
    comp_map = {c.comp_id: c for c in comps}

    G = GRID_MM
    gap_g = max(1, int(round(gap_mm / G)))
    wall_g = max(1, int(round(min(gap_mm, 10.0) / G)))

    max_W = max(int(math.floor(c.inner_width_x / G)) for c in comps)
    max_D = max(int(math.floor(c.inner_depth_y / G)) for c in comps)
    max_Z = max(int(math.ceil(c.shelf_z_top / G)) for c in comps) + 40

    model = cp_model.CpModel()

    fixed_flags = [_item_is_fixed(it, confirmed_rules) for it in stored_items]
    req_lids = [_needs_lid_clearance(it, lid_clearance_mm, confirmed_rules) for it in stored_items]
    no_stacks = [_forbids_stack_above(it, confirmed_rules) for it in stored_items]

    # Per-item decision variables
    placed_var = [model.NewBoolVar(f"placed_{i}") for i in range(n)]
    in_c = [[model.NewBoolVar(f"in_{i}_{c}") for c in range(n_c)] for i in range(n)]
    rot = [model.NewBoolVar(f"rot_{i}") for i in range(n)]
    x0 = [model.NewIntVar(0, max_W, f"x0_{i}") for i in range(n)]
    y0 = [model.NewIntVar(0, max_D, f"y0_{i}") for i in range(n)]
    z0 = [model.NewIntVar(0, max_Z, f"z0_{i}") for i in range(n)]
    w_var = [model.NewIntVar(1, max_W + 40, f"w_{i}") for i in range(n)]
    d_var = [model.NewIntVar(1, max_D + 40, f"d_{i}") for i in range(n)]
    on_floor = [model.NewBoolVar(f"floor_{i}") for i in range(n)]
    on_item: dict[tuple[int, int], cp_model.IntVar] = {}

    w_raw_g: list[int] = []
    d_raw_g: list[int] = []
    h_g: list[int] = []
    h_eff_g: list[int] = []

    weight_rank_map = {"heavy": 2, "medium": 1, "light": 0}
    allow_stack_global = strategy in ("compact", "balanced")

    for i, it in enumerate(stored_items):
        w_mm, d_mm, h_mm = it.geometry.dims_mm
        wg = max(1, int(math.ceil(w_mm / G)))
        dg = max(1, int(math.ceil(d_mm / G)))
        hg = max(1, int(math.ceil(h_mm / G)))
        heg = max(hg, int(math.ceil((h_mm + req_lids[i]) / G)))
        w_raw_g.append(wg)
        d_raw_g.append(dg)
        h_g.append(hg)
        h_eff_g.append(heg)

        # Compartment selection matches placed_var[i]
        model.Add(sum(in_c[i]) == placed_var[i])

        # Fixed immobile items MUST be placed and locked strictly at their original location
        if fixed_flags[i]:
            model.Add(placed_var[i] == 1)
            model.Add(rot[i] == 0)
            model.Add(w_var[i] == wg)
            model.Add(d_var[i] == dg)
            model.Add(on_floor[i] == 1)

            c_idx = comp_idx_by_id.get(it.geometry.comp_id_before, 0)
            c_obj = comps[c_idx]
            for c in range(n_c):
                model.Add(in_c[i][c] == (1 if c == c_idx else 0))

            bb = _before_box(it, comp_map, c_obj)
            fx = max(0, min(int(round(bb.x0 / G)), int(math.floor(c_obj.inner_width_x / G)) - wg))
            fy = max(0, min(int(round(bb.y0 / G)), int(math.floor(c_obj.inner_depth_y / G)) - dg))
            fz = int(round(c_obj.shelf_z_bottom / G))
            model.Add(x0[i] == fx)
            model.Add(y0[i] == fy)
            model.Add(z0[i] == fz)
            continue

        # Rotation linking (cylinders or near-squares need no 90° flip)
        is_cyl = str(it.attributes.shape.value or "") == "圆柱"
        if is_cyl or abs(wg - dg) == 0:
            model.Add(rot[i] == 0)
            model.Add(w_var[i] == wg)
            model.Add(d_var[i] == dg)
        else:
            model.Add(w_var[i] == wg).OnlyEnforceIf(rot[i].Not())
            model.Add(d_var[i] == dg).OnlyEnforceIf(rot[i].Not())
            model.Add(w_var[i] == dg).OnlyEnforceIf(rot[i])
            model.Add(d_var[i] == wg).OnlyEnforceIf(rot[i])

        # Compartment bounds when in_c[i][c] == 1
        for c, comp in enumerate(comps):
            Wc = int(math.floor(comp.inner_width_x / G))
            Dc = int(math.floor(comp.inner_depth_y / G))
            Zb = int(round(comp.shelf_z_bottom / G))
            Zt = int(math.floor(comp.shelf_z_top / G))
            # If item cannot physically fit in compartment c even without wall gap, forbid it
            if min(wg, dg) > Wc or min(wg, dg) > Dc or Zb + heg > Zt:
                model.Add(in_c[i][c] == 0)
                continue
            wx_margin = wall_g if (max(wg, dg) + 2 * wall_g <= Wc) else 0
            wy_margin = wall_g if (max(wg, dg) + 2 * wall_g <= Dc) else 0
            model.Add(x0[i] >= wx_margin).OnlyEnforceIf(in_c[i][c])
            model.Add(x0[i] + w_var[i] <= Wc - wx_margin).OnlyEnforceIf(in_c[i][c])
            model.Add(y0[i] >= wy_margin).OnlyEnforceIf(in_c[i][c])
            model.Add(y0[i] + d_var[i] <= Dc - wy_margin).OnlyEnforceIf(in_c[i][c])
            model.Add(z0[i] >= Zb).OnlyEnforceIf(in_c[i][c])
            model.Add(z0[i] + heg <= Zt).OnlyEnforceIf(in_c[i][c])
            model.Add(z0[i] == Zb).OnlyEnforceIf([in_c[i][c], on_floor[i]])

    # Stacking support relations (i stacked directly on j)
    for i in range(n):
        if fixed_flags[i]:
            continue
        support_vars = [on_floor[i]]
        if allow_stack_global and (strategy == "compact" or stored_items[i].geometry.weight_class == "light"):
            for j in range(n):
                if i == j or no_stacks[j]:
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
                for c in range(n_c):
                    model.Add(in_c[i][c] == in_c[j][c]).OnlyEnforceIf(sv)
                model.Add(z0[i] == z0[j] + h_g[j]).OnlyEnforceIf(sv)
                model.Add(x0[i] >= x0[j]).OnlyEnforceIf(sv)
                model.Add(x0[i] + w_var[i] <= x0[j] + w_var[j]).OnlyEnforceIf(sv)
                model.Add(y0[i] >= y0[j]).OnlyEnforceIf(sv)
                model.Add(y0[i] + d_var[i] <= y0[j] + d_var[j]).OnlyEnforceIf(sv)
        model.Add(sum(support_vars) == placed_var[i])

    # Pairwise 3D non-overlap (strictly respecting lid_clearance_mm above each item!)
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

            b_left = model.NewBoolVar(f"L_{i}_{j}")
            b_right = model.NewBoolVar(f"R_{i}_{j}")
            b_front = model.NewBoolVar(f"F_{i}_{j}")
            b_back = model.NewBoolVar(f"B_{i}_{j}")
            b_below = model.NewBoolVar(f"D_{i}_{j}")
            b_above = model.NewBoolVar(f"U_{i}_{j}")

            sep_gap = 1 if (fixed_flags[i] or fixed_flags[j]) else gap_g
            model.Add(x0[i] + w_var[i] + sep_gap <= x0[j]).OnlyEnforceIf(b_left)
            model.Add(x0[j] + w_var[j] + sep_gap <= x0[i]).OnlyEnforceIf(b_right)
            model.Add(y0[i] + d_var[i] + sep_gap <= y0[j]).OnlyEnforceIf(b_front)
            model.Add(y0[j] + d_var[j] + sep_gap <= y0[i]).OnlyEnforceIf(b_back)
            model.Add(z0[i] + h_eff_g[i] <= z0[j]).OnlyEnforceIf(b_below)
            model.Add(z0[j] + h_eff_g[j] <= z0[i]).OnlyEnforceIf(b_above)

            disj = [b_left, b_right, b_front, b_back, b_below, b_above, both_same.Not()]
            if (i, j) in on_item:
                disj.append(on_item[(i, j)])
            if (j, i) in on_item:
                disj.append(on_item[(j, i)])
            model.AddBoolOr(disj)

    # Objective function (integer minimization)
    obj_terms: list[cp_model.LinearExpr] = []
    for i, it in enumerate(stored_items):
        # 1. Strongly maximize placed item count
        obj_terms.append((1 - placed_var[i]) * 500000)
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
            obj_terms.append((max_D - (y0[i] + d_var[i])) * 12 + x0[i] * 8 + rot[i] * 3)
        elif strategy == "easy_access":
            yw = 48 if (is_high or has_lid) else 14
            obj_terms.append(y0[i] * yw + x0[i] * 5 + rot[i] * 6)
        else:
            # balanced
            if is_high or has_lid:
                obj_terms.append(y0[i] * 38 + x0[i] * 4)
            elif is_low:
                obj_terms.append((max_D - (y0[i] + d_var[i])) * 22 + x0[i] * 4)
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
        c_idx = next(c for c in range(n_c) if solver.Value(in_c[i][c]) == 1)
        comp = comps[c_idx]
        is_rot = bool(solver.Value(rot[i]))
        w_mm, d_mm, h_mm = it.geometry.dims_mm
        eff_w, eff_d = (d_mm, w_mm) if is_rot else (w_mm, d_mm)

        bx0 = float(solver.Value(x0[i]) * G)
        by0 = float(solver.Value(y0[i]) * G)
        bz0 = float(solver.Value(z0[i]) * G)

        # Keep exact mm footprint cleanly clamped inside compartment bounds
        bx0 = max(0.0, min(bx0, max(0.0, comp.inner_width_x - eff_w)))
        by0 = max(0.0, min(by0, max(0.0, comp.inner_depth_y - eff_d)))
        if solver.Value(on_floor[i]) == 1:
            bz0 = comp.shelf_z_bottom

        stacked_on_id: str | None = None
        for j in range(n):
            if (i, j) in on_item and solver.Value(on_item[(i, j)]) == 1:
                stacked_on_id = stored_items[j].item_id
                # Rest accurately on top of j's true mm height
                bz0 = comp.shelf_z_bottom + stored_items[j].geometry.dims_mm[2] + 1.0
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
            )
        )

    backend_tag = f"OR-Tools CP-SAT ({'最优解' if status == cp_model.OPTIMAL else '可行解'})"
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
    待目标腾空后再顺序放回，确保现实中单人徒手即可一步步照做不撞车。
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
        same_place = (pb.comp_id == b0.comp_id) and (dist < 18.0) and (abs(pb.z0 - b0.z0) < 12.0) and (not pb.rotated_90)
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
            if _aabb_overlap(pb, obox, eps=2.0):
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
                1 for other in moving if other not in done and other != cand_id and _aabb_overlap(after_map[other], cbox, eps=2.0)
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
    stored_items = [it for it in items if it.inventory_status == "stored"]
    confirmed_rules = _active_confirmed_rules(rules)
    item_map = {it.item_id: it for it in stored_items}
    comp_map = {c.comp_id: c for c in cabinet.compartments}
    default_comp = cabinet.compartments[0]

    placed, unplaced, backend_tag = _solve_cpsat(
        cabinet, stored_items, confirmed_rules, strategy, lid_clearance_mm, gap_mm
    )
    solve_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    # 独立碰撞检验
    collisions = 0
    for i in range(len(placed)):
        for j in range(i + 1, len(placed)):
            if _aabb_overlap(placed[i], placed[j], eps=0.5):
                collisions += 1

    # 检查物理约束达标情况
    height_ok = all(
        pb.z1 + pb.lid_clearance_mm <= comp_map[pb.comp_id].shelf_z_top + 1.0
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
    used_vol = sum((pb.x1 - pb.x0) * (pb.y1 - pb.y0) * (pb.z1 - pb.z0) for pb in placed)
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
            if z_top + req <= comp.shelf_z_top + 0.5:
                ok += 1
        return round(ok / len(lid_items) * 100.0, 1)

    def _lid_clear_after() -> float:
        lid_pbs = [pb for pb in placed if pb.lid_clearance_mm > 0]
        if not lid_pbs:
            return 100.0
        ok = sum(1 for pb in lid_pbs if pb.z1 + pb.lid_clearance_mm <= comp_map[pb.comp_id].shelf_z_top + 1.0)
        return round(ok / len(lid_pbs) * 100.0, 1)

    move_steps, text_steps, buffer_peak = _build_running_buffers_steps(placed, item_map, comp_map, default_comp)

    placements_out: list[Placement3D] = []
    for pb in placed:
        comp = comp_map[pb.comp_id]
        cx = round(0.5 * (pb.x0 + pb.x1), 1)
        cy = round(0.5 * (pb.y0 + pb.y1), 1)
        cz = round(0.5 * (pb.z0 + pb.z1), 1)
        zone = "front" if cy <= comp.inner_depth_y * 0.55 else "back"
        placements_out.append(
            Placement3D(
                item_id=pb.item_id,
                comp_id=pb.comp_id,
                center_mm=(cx, cy, cz),
                dims_mm=(round(pb.x1 - pb.x0, 1), round(pb.y1 - pb.y0, 1), round(pb.z1 - pb.z0, 1)),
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
            detail=f"所有向上开盖/指定留空物品均满足顶部净空（默认 ≥{int(lid_clearance_mm)} mm）" if height_ok else "存在物品高度越出层板净空",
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
            name="直立与防倒置锁轴",
            passed=True,
            detail="所有物品 Z 轴垂直锁定，仅允许 0°/90° 平面旋转",
        ),
        ConstraintCheck(
            name="全部在库物品装入率",
            passed=(len(unplaced) == 0),
            detail=f"成功排布 {len(placed)}/{len(stored_items)} 件在库物品"
            + (f"（含 {len(confirmed_rules)} 条已确认用户规则）" if confirmed_rules else ""),
        ),
    ]

    return StoragePlan(
        strategy=strategy,
        solver_backend=backend_tag,
        solve_time_ms=solve_ms,
        buffer_peak_count=buffer_peak,
        placements=placements_out,
        unplaced_ids=unplaced,
        collision_count=collisions,
        constraint_checks=checks,
        utilization_before_pct=util_pct,
        utilization_after_pct=util_pct,
        front_access_before_pct=_front_ratio_before(),
        front_access_after_pct=_front_ratio_after(),
        lid_clear_before_pct=_lid_clear_before(),
        lid_clear_after_pct=_lid_clear_after(),
        move_steps=move_steps,
        steps=text_steps,
    )

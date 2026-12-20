"""单独承托面上的凸棱柱排布。位置在网格上，碰撞面不向网格角退化。

对一对部件，任选一个有效外法向分离，或高度不相交。投影的平移项是网格原点，
两个姿态的极值差是转向布尔变量的系数。原位固定件保留网格以下的毫米余量。
"""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil, floor, hypot

from .poly import AXES, axes, envelope_for, placed_parts, rotate_xy, within_polygon
from .support import platform_xy, supported_by

SCALE = 10000  # 投影量 0.0001 mm；外扩取整，不放松间距
DIRECTIONS = (*AXES, *((-x, -y) for x, y in AXES))


def down(v):
    return floor(v * SCALE + 1e-7)


def up(v):
    return ceil(v * SCALE - 1e-7)


@dataclass
class Piece:
    # (nx,ny) → (0°/90° 两种最大投影, 能提供该法向的转角集合)
    supports: dict
    low: int
    high: int


def profile_pieces(item, grid, fixed, clearance):
    """已知部件是外接八方向棱柱。按 0/90° 分别预投影，以落位外尺寸的左前角为基准。"""
    g = item.geometry
    w, d, h = g.dims_mm
    env = envelope_for(item)
    if fixed:
        x, y, _ = g.center_before_mm
        # 保持与固定件变量的向下取整锚点一致。
        centers = ((x - floor((x - w/2)/grid)*grid, y - floor((y - d/2)/grid)*grid),) * 2
    else:
        centers = ((w/2, d/2), (d/2, w/2))
    result = []
    for part in env.parts:
        options = []
        for index, (cx, cy) in enumerate(centers):
            angle = 0 if fixed else index * 90
            xy = [(cx + x, cy + y) for x, y in (rotate_xy(*p, angle) for p in part.xy)]
            normals = tuple(axes(xy))
            options.append((xy, normals))
        support = {}
        for direction in DIRECTIONS:
            u, v = direction
            values, active = [], []
            for idx, (xy, normals) in enumerate(options):
                values.append(up(max(x*u + y*v for x, y in xy)))
                if any(u*x + v*y > hypot(u, v) - 1e-9 for x, y in normals):
                    active.append(idx)
            support[direction] = (values, active)
        # 有开盖要求时，保守地把各部件投影向上延展直到净空末端。
        z1 = h + clearance if clearance else part.z1 + h/2
        result.append(Piece(support, down(part.z0 + h/2), up(z1)))
    return result


def constrain_pair(model, i, j, parts, x, y, rot, lift, grid, gap, exemptions):
    """约束每一对凸部件，不能因为某一对已经错开就放过其余部件。"""
    cache = {}
    x_diff, y_diff = x[i] - x[j], y[i] - y[j]

    def separation(signature, condition):
        if signature not in cache:
            flag = model.NewBoolVar(f"sep_{i}_{j}_{len(cache)}")
            model.Add(condition).OnlyEnforceIf(flag)
            cache[signature] = flag
        return cache[signature]

    for a in parts[i]:
        for b in parts[j]:
            vertical = [(i, j, a.high - b.low), (j, i, b.high - a.low)]
            if any(not lift[p] and dist <= 0 for p, _, dist in vertical):
                continue
            choices = list(exemptions)
            for p, q, dist in vertical:
                if lift[q] or dist <= 0:
                    hi = sum(val * sv for _, val, sv in lift[p])
                    lo = sum(val * sv for val, _, sv in lift[q])
                    choices.append(separation(("z", p, dist), hi + dist <= lo))
            for u, v in DIRECTIONS:
                va, ia = a.supports[u, v]
                vb, ib = b.supports[-u, -v]
                if not ia and not ib:
                    continue
                # 选择这个方向要求左件有对应的外法线，或右件有相反法线。
                limited = len(ia) < 2 and len(ib) < 2
                allowed = (tuple(ia), tuple(ib)) if limited else ()
                ca, cb = va[1] - va[0], vb[1] - vb[0]
                bound = -va[0] - vb[0] - up(gap * hypot(u, v))
                signature = (u, v, ca, cb, bound, allowed)
                if signature not in cache:
                    condition = grid*SCALE * (u*x_diff + v*y_diff) + ca*rot[i] + cb*rot[j] <= bound
                    flag = separation(signature, condition)
                    if limited:
                        literals = [rot[key] if index else rot[key].Not()
                                    for key, modes in ((i, ia), (j, ib)) for index in modes]
                        model.AddBoolOr(literals).OnlyEnforceIf(flag)
                choices.append(cache[signature])
            model.AddBoolOr(choices)


def center_stack(model, sv, i, j, items, caps, feet, x, y, rot, grid, gap):
    """只允许已知承重的居中单件。保留真实质心投影在底座脚点内，且外壳不跨台面。"""
    top, base = items[i], items[j]
    margin = max(2., min(gap, 12.))
    env = envelope_for(top)
    tw, td, th = top.geometry.dims_mm
    bw, bd, bh = base.geometry.dims_mm
    for rt, (w, d) in enumerate(((tw, td), (td, tw))):
        for rb, (u, v) in enumerate(((bw, bd), (bd, bw))):
            dx, dy = round((u-w)/(2*grid)), round((v-d)/(2*grid))
            center = (w/2 + dx*grid, d/2 + dy*grid, bh + th/2)
            cap = platform_xy(caps[j], (u/2, v/2, bh/2), rb*90)
            parts = placed_parts(env, center, rt*90)
            mx, my = rotate_xy(*feet[i]["centroid_mm"][:2], rt*90)
            project = rotate_xy(center[0]+mx-u/2, center[1]+my-v/2, -rb*90)
            mode = [sv, rot[i] if rt else rot[i].Not(), rot[j] if rb else rot[j].Not()]
            if not (supported_by(cap, parts, margin) and within_polygon(feet[j]["hull_mm"], [project], 1.)):
                model.AddBoolOr([q.Not() for q in mode])
                continue
            model.Add(x[i] == x[j] + dx).OnlyEnforceIf(mode)
            model.Add(y[i] == y[j] + dy).OnlyEnforceIf(mode)

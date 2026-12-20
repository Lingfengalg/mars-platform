"""按用途、体量和承托关系整理开放空间。搜索是确定性启发式，不假设有柜壁，也不声明全局最优。"""

from __future__ import annotations

from collections import defaultdict
from math import ceil
from time import perf_counter

from .poly import EPS, rotate_xy
from .furnishings import furniture_lock, is_furniture, structural
from .schemas import ConstraintCheck, MoveStep, PlanRequest, StoragePlan
from .space_candidates import filter_sites
from .space_geometry import CLEARABLE, FLOOR, SpaceModel, chain_for, pad_clear, pair_margin, separated, work_pad, xy_bounds
from .support import supported_by
from .space_replay import replay_steps
from .space_zones import suggested_zones

PLAN_SCHEMA = "anchored_levels_v7"

ISSUES = {
    "BOUNDARY": "超出记录范围", "AISLE": "占用留空区", "REST": "底面不稳", "FIXED": "锁定位移",
    "FLOAT": "没有落到底面", "PARENT": "缺支座或承托成环", "SUPPORT": "顶面不宜承托",
    "OVERHANG": "超出安全承托面", "HEIGHT_CHAIN": "叠放层数超限", "MASS": "上件重量未知",
    "LOAD": "累计超载或缺少上限", "COLLISION": "多面体相交或阻挡开盖", "GAP": "未达到水平间距",
    "UNPLACED": "未找到合适位置", "ORDER": "未找到满足支撑依赖的次序",
    "WORK_PAD": "占用桌面操作区", "ACCESS": "挡住家具正面或桌下活动区",
    "LEVEL": "所在层板不存在", "HEADROOM": "层内净高不足", "LEVEL_LOAD": "该层超载或未核实上限",
    "PULL": "层内物品不能从正面水平取出", "BALANCE": "叠放后的重心投影未通过底面检查",
    "REPLAY": "搬移顺序复核未通过",
    "CLEAR_TOP": "腾空指定顶面", "RECLASSIFY": "改放到对应用途", "LEVEL_GROUP": "与指定层板用途不符",
}


def _order(m, k):
    it = m.items[k]
    g = it.geometry
    area = g.dims_mm[0] * g.dims_mm[1]
    return (0 if it.role == "furniture" else 1 if max(g.dims_mm) >= 500 else 2,
            0 if m.caps[k]["status"] == "eligible" else 1, -area, k)


def _supports(m, key, poses, loads):
    it = m.items[key]
    if (it.role != "object" or is_furniture(it) or m.tags[key] == "待分类"
            or max(it.geometry.dims_mm) >= 500 or not it.weight_g):
        return []
    scored = []
    for k, pose in poses.items():
        if k == key or pose.level != "top" or not m.caps[k]["usable_levels"]:
            continue
        # 不在纸面堆放液体、电脑、电器；硬箱顶只给干燥的扁平小件使用。
        base = m.items[k]
        if base.role != "furniture" and (it.geometry.profile != "book" or it.geometry.dims_mm[2] > 100):
            continue
        try:
            ancestors = [k, *chain_for(k, poses)]
        except ValueError:
            continue
        preference = 0 if base.role == "object" and m.cfg.strategy != "easy_access" else 1
        lower_first = ("PREFER_BOTTOM" in m.prefs[key] or it.geometry.access_frequency == "low"
                       or it.weight_g >= 1000 or it.geometry.profile in {"pouch", "lidded_bin", "crate"})
        for level in m.caps[k]["usable_levels"]:
            if m.level_group(k, level) != m.tags[key] or not m.can_carry(key, ancestors, loads, level):
                continue
            if level == "top" and "PREFER_BOTTOM" in m.prefs[key]:
                continue
            if not m.tier_fits(key, k, level, poses):
                continue
            # 高频物品优先桌面或架子中层，重而不常用的物品优先下层。
            height = m.height(pose, level)
            if "PREFER_TOP_COMP" in m.prefs[key]:
                rank = -height
            elif lower_first:
                rank = height
            elif base.geometry.profile == "rack":
                rank = abs(900 - height)
            else:
                rank = 0 if level == "top" else 1
            scored.append((0 if level in base.level_groups else 1, preference, rank, k, level))
    return [(k, level) for _, _, _, k, level in sorted(scored)]


def _axis_candidates(lo, hi, anchor, step, edges):
    if hi < lo - EPS:
        return []
    values = [min(hi, max(lo, anchor)), lo, hi, (lo + hi) * .5]
    values += [e for e in edges if lo <= e <= hi]
    step = max(step, (hi - lo) / 14, 1.)
    values += [lo + i * step for i in range(1, ceil((hi - lo) / step))]
    return sorted(set(round(v, 5) for v in values), key=lambda v: (abs(v - anchor), v))


def _anchor(m, key, on_floor):
    g = m.items[key].geometry
    profile = g.profile
    if on_floor and profile in ("desk", "workbench"):
        return .5, 1.
    if on_floor and profile == "chair":
        return .5, .05
    if profile == "dryer":
        return .77, .7
    if profile == "spanner" and not on_floor:
        # 薄工具优先横向靠前，避免在仍有空间时塞进立柱与大件之间的细缝。
        return .78, .12
    if m.cfg.strategy == "compact":
        return (0., 1.)
    if on_floor and profile in ("stool", "cart"):
        return .5, .64
    if on_floor and profile == "suitcase":
        return .7, .65
    if profile == "lamp":
        return .1, .9
    if profile == "laptop":
        return .5, .32
    if (g.access_frequency == "high" or "PREFER_FRONT" in m.prefs[key]) and m.cfg.strategy == "easy_access":
        return .5, .05
    if profile == "book":
        return .85, .75
    if g.access_frequency == "high" or "PREFER_FRONT" in m.prefs[key]:
        return .33, .20
    return .25, .80


def _drop(m, key, poses, parent, rect, *, level="top", limit=480):
    """先粗筛范围与邻接点，最后用每个凸部件的真实投影、竖向区间和留空要求决定。"""
    it = m.items[key]
    w, d, h = it.geometry.dims_mm
    gap = m.cfg.gap_mm
    ground = parent == FLOOR
    bottom = 0. if ground else m.height(poses[parent], level)
    top = bottom + h + m.clear[key]
    cap = None if ground else m.polygon(poses[parent], level)
    # 在已有支座的局部坐标里排齐物品。不能为得到整齐的坐标把桌子旋正。
    ox, oy, base_yaw = (0., 0., 0.) if ground else (*poses[parent].center[:2], poses[parent].yaw)
    x0, y0, width, depth = rect
    fx, fy = _anchor(m, key, ground)
    ax, ay = x0 + width * fx, y0 + depth * fy
    if level != "top" and it.geometry.profile != "spanner":
        ay = y0 + depth * .40
    if not ground and m.items[parent].role == "object":
        ax, ay = x0 + width / 2, y0 + depth / 2
    chair_yaw = None
    if it.geometry.profile == "chair":
        # 椅背在局部 +Y；配对时朝向桌面而非把靠背顶住桌沿。
        desks = [p for k, p in poses.items() if m.items[k].geometry.profile == "desk" and m.tags[k] == m.tags[key]]
        if desks:
            desk = min(desks, key=lambda p: (p.center[0] - ax)**2 + (p.center[1] - ay)**2)
            dy = m.items[desk.key].geometry.dims_mm[1] / 2 + d / 2 + 215.
            u, v = rotate_xy(0, -dy, desk.yaw)
            ax, ay = desk.center[0] + u, desk.center[1] + v
            chair_yaw = (desk.yaw + 180) % 360
    relevant = [p for p in poses.values() if top > p.bottom and bottom < p.top + p.clearance]
    blocked = [p.bounds for p in relevant]
    blocked += [(x, y, x + dx, y + dy) for x, y, dx, dy in (z.rect_mm for z in m.lanes)]
    if not ground:
        blocked = [xy_bounds(rotate_xy(x - ox, y - oy, -base_yaw)
                             for x in (left, right) for y in (front, back))
                   for left, front, right, back in blocked]
    options = []
    for yaw in ((chair_yaw,) if chair_yaw is not None else (0, 90)):
        u, v = rotate_xy(w / 2, d / 2, yaw)
        r, t = rotate_xy(w / 2, -d / 2, yaw)
        a, b = max(abs(u), abs(r)), max(abs(v), abs(t))
        margin = min(12., max(2., gap)) if cap else 0
        sx = [c + delta for left, _, right, _ in blocked for c, delta in ((left, -a-gap), (right, a+gap))]
        sy = [c + delta for _, front, _, back in blocked for c, delta in ((front, -b-gap), (back, b+gap))]
        xs = _axis_candidates(x0 + margin + a, x0 + width - margin - a, ax, .6 * a, sx)
        ys = _axis_candidates(y0 + margin + b, y0 + depth - margin - b, ay, .6 * b, sy)
        if not xs or not ys:
            continue
        for x in xs[:32]:
            for y in ys[:32]:
                # 偏好是距离，不是硬边界；需要时能避开大件，利用桌腿间的空隙。
                dist = ((x - ax) / width) ** 2 + ((y - ay) / depth) ** 2
                penalty = (.55 if it.role == "furniture" else .065) if yaw else 0
                options.append((dist + penalty, yaw, x, y))
    def candidates():
        ordered = sorted(options)[:limit]
        yield from ordered[:5]
        yield from filter_sites(m, key, parent, poses, relevant, cap, bottom,
                                (ox, oy, base_yaw), margin, level, ordered[5:])

    for _, yaw, x, y in candidates():
        dx, dy = rotate_xy(x, y, base_yaw)
        po = m.pose(key, parent, (ox + dx, oy + dy, bottom + h / 2), (yaw + base_yaw) % 360, level)
        if not m.within(po) or m.in_lane(po) or m.in_access(po):
            continue
        if it.geometry.front_clearance_mm:
            reserved = m.floor_regions({key: po})
            if any(m.in_access(other, reserved) for other in poses.values()):
                continue
        if cap and not supported_by(cap, po.parts, margin):
            continue
        if cap and not pad_clear(m.items, poses[parent], po):
            continue
        if (all(separated(po, other, pair_margin(m.items, po, other, gap)) for other in relevant)
                and m.stable_with(poses, po) and m.preserves_pulls(po, poses)):
            return po
    return None


def _suitable(m, k, poses, loads):
    """原位合适且安全就不搬。空间不足时可以释放这些散件，但不释放固定物。"""
    p = m.initial[k]
    if (m.foot[k]["status"] == "UNSTABLE" or not m.within(p) or m.in_lane(p) or m.in_access(p)
            or is_furniture(m.items[k]) or "PREFER_FRONT" in m.prefs[k] or "PREFER_TOP_COMP" in m.prefs[k]):
        return False
    if p.parent == FLOOR:
        zone = m.zone(p)
        if m.tags[k] != "待分类" and (not zone or m.tags[k] not in zone.groups):
            return False
        if abs(p.bottom) > .05 or _supports(m, k, poses, loads):
            return False
    else:
        parent = poses.get(p.parent)
        if (not parent or not _same_pose(parent, m.initial[p.parent]) or not m.platform(parent.key, p.level) or abs(p.bottom - m.height(parent, p.level)) > .05
                or (p.parent, p.level) not in _supports(m, k, poses, loads)
                or not supported_by(m.polygon(parent, p.level), p.parts, max(2., min(12., m.cfg.gap_mm)))
                or not pad_clear(m.items, parent, p) or not m.stable_with(poses, p)):
            return False
    return (all(separated(p, other, pair_margin(m.items, p, other, m.cfg.gap_mm)) for other in poses.values())
            and m.preserves_pulls(p, poses))


def _hold(m, poses, loads):
    # 由下到上，只保留依赖链完整的原位，不会为了少一步把上件留在半空。
    for _ in range(3):
        held = 0
        for k in m.items:
            if k in poses or not _suitable(m, k, poses, loads):
                continue
            poses[k] = m.initial[k]
            for parent in chain_for(k, poses):
                loads[parent] = loads.get(parent, 0) + m.items[k].weight_g
            held += 1
        if not held:
            break


def _assign(m, *, preserve=True):
    poses = {k: m.initial[k] for k in m.items if k in m.locked}
    _, loads = m.audit(poses)
    m.access = m.floor_regions(poses)
    movable = sorted(set(m.items) - m.locked, key=lambda key: _order(m, key))
    for k in movable:
        if not is_furniture(m.items[k]):
            continue
        if m.foot[k]["status"] != "UNSTABLE":
            targets = [z.rect_mm for z in m.zones if m.tags[k] in z.groups]
            for rect in [*targets, (0, 0, m.space.width_mm, m.space.depth_mm)]:
                if p := _drop(m, k, poses, FLOOR, rect, limit=1200):
                    poses[k] = p
                    break
    m.access = m.floor_regions(poses)
    if preserve:
        _hold(m, poses, loads)
    for k in movable:
        if k in poses or is_furniture(m.items[k]):
            continue
        if m.foot[k]["status"] == "UNSTABLE":
            continue
        p = None
        for parent, level in _supports(m, k, poses, loads):
            x0, y0, x1, y1 = xy_bounds(m.platform(parent, level)["polygon_mm"])
            p = _drop(m, k, poses, parent, (x0, y0, x1 - x0, y1 - y0), level=level)
            if p:
                for ancestor in [parent, *chain_for(parent, poses)]:
                    loads[ancestor] = loads.get(ancestor, 0) + m.items[k].weight_g
                break
        if not p:
            rects = [z.rect_mm for z in m.zones if m.tags[k] in z.groups]
            rects += [z.rect_mm for z in m.zones if not z.groups]
            rects.append((0, 0, m.space.width_mm, m.space.depth_mm))
            for rect in rects:
                p = _drop(m, k, poses, FLOOR, rect, limit=1200)
                if p:
                    break
        if p:
            poses[k] = p
    # 让出散件原位可解决空间不足或台面碎片化时，才考虑重新排一次。
    if preserve and any(k in poses and poses[k] is m.initial[k] for k in movable):
        def quality(arrangement):
            stats = m.metrics(arrangement)
            changes = sum(not _same_pose(v, m.initial[j]) for j, v in arrangement.items())
            return len(arrangement), -stats["loose_small"], stats["grouped"], -changes

        occupied = {poses[k].parent for k in movable if k in poses and poses[k] is m.initial[k]} - {FLOOR}
        stranded = bool(occupied) and any(p.parent == FLOOR and occupied.intersection(j for j, _ in _supports(m, k, poses, loads))
                                          for k, p in poses.items())
        if len(poses) < len(m.items) or stranded:
            alternate = _assign(m, preserve=False)
            if quality(alternate) > quality(poses):
                return alternate
    return poses


def _same_pose(a, b):
    return a.parent == b.parent and a.level == b.level and a.yaw == b.yaw and all(abs(u - v) < 1e-5 for u, v in zip(a.center, b.center))


def _staging(m, k, final, live, staged):
    """为循环依赖找真实的空地，既不占通道，也不挤入桌下或占掉后续目标。"""
    w, d, h = m.items[k].geometry.dims_mm
    gap = max(m.cfg.gap_mm, 25)
    width, depth = m.space.width_mm, m.space.depth_mm
    source = live[k].center
    choices = []
    for yaw, a, b in ((0, w/2, d/2), (90, d/2, w/2)):
        xs = _axis_candidates(a + gap, width - a - gap, source[0], a, [])
        ys = _axis_candidates(b + gap, depth - b - gap, source[1], b, [])
        for x in xs:
            for y in ys:
                choices.append(((x - source[0])**2 + (y - source[1])**2, x, y, yaw))
    others = [*final.values(), *live.values(), *staged.values()]
    for _, x, y, yaw in sorted(choices):
        site = m.pose(k, FLOOR, (round(x, 1), round(y, 1), h / 2), yaw)
        u, v, r, t = site.bounds
        if not m.in_lane(site) and not m.in_access(site) and m.preserves_pulls(site, final) and all(
            max(p.bounds[0] - r, u - p.bounds[2], p.bounds[1] - t, v - p.bounds[3]) >= gap for p in others
        ):
            return site
    return None


def _sequence(m, final):
    """依赖排序：先卸下妨碍移动的上件，再放支座和上件。暂存位置及搬运路径未经现场验证。"""
    live = dict(m.initial)
    staged = {}
    pending = {k for k in final if not _same_pose(final[k], live[k])}
    for k in final:
        if any(j in pending for j in chain_for(k, live)):
            pending.add(k)
    # 有些顶面本来可承重，后被明确要求腾空。优先卸下上件，不挪动支座。
    clear_top = {k for k, p in live.items() if p.level == "top" and p.parent in m.items
                 and m.caps[p.parent].get("unload_only_mm")}
    held, steps, text = set(), [], []
    peak = 0

    def add(k, action, reason):
        site = _staging(m, k, final, live, staged) if action == "move_to_buffer" else None
        if site:
            staged[k] = site
            dest = site.as_placement(m.items[k], False, m.space.depth_mm, "地面暂存").move_instruction
        elif action == "move_to_buffer":
            dest = "需另找空位暂存"
        else:
            dest = final[k].as_placement(m.items[k], False, m.space.depth_mm, m.destination(final[k])).move_instruction
        steps.append(MoveStep(step_no=len(steps) + 1, action=action, item_id=k, item_name=m.names[k],
                              from_desc="暂存区" if k in held else m.destination(live[k]),
                              to_desc=dest, reason=reason, staging_center_mm=site.center if site else None,
                              staging_yaw_deg=site.yaw if site else None))
        text.append(f"{len(steps)}. {m.names[k]}：{steps[-1].from_desc} → {dest}")

    while pending:
        free = pending - {p.parent for p in live.values()} - m.locked
        options = sorted(free, key=lambda k: (k not in held, k not in clear_top, _order(m, k)))
        for k in options:
            if k in live and m.pull_blocker(live[k], live):
                continue
            p = final[k]
            if m.pull_blocker(p, live):
                continue
            if p.parent != FLOOR and (p.parent in pending or p.parent not in live):
                continue
            if any(not separated(p, other, 0) for j, other in live.items() if j != k):
                continue
            if not m.stable_with(live, p):
                continue
            add(k, "place_from_buffer" if k in held else "place_direct",
                "移走上件，原位家具顶面留空" if k in clear_top else
                "先落稳支座，再放上件" if p.parent != FLOOR else "依次清空目标位置")
            live[k] = p
            held.discard(k)
            staged.pop(k, None)
            pending.remove(k)
            break
        else:
            # 先卸上件；遇到家具互占目标时，选能解除阻塞的最小件，而非先把大桌挪出去。
            blockers = {p.parent for p in live.values() if p.parent in pending}
            blockers.update(j for k in pending for j in live if k != j and not separated(final[k], live[j], 0))
            def cost(j):
                g = m.items[j].geometry
                return (g.comp_id_before not in pending, j not in blockers, g.dims_mm[0] * g.dims_mm[1], j)

            k = min((j for j in options if j in live and not m.pull_blocker(live[j], live)), key=cost, default=None)
            if k is None:
                return [], [], 0, False
            add(k, "move_to_buffer", "先清空承托物或解除目标位置占用")
            held.add(k)
            del live[k]
            peak = max(peak, len(held))
    return steps, text, peak, True


def compute_space_plan(scene, request=None):
    start = perf_counter()
    cfg = request or PlanRequest()
    m = SpaceModel(scene, cfg)
    suggested = [] if m.zones else suggested_zones(m)
    m.zones.extend(suggested)
    source_issues, source_loads = m.audit(m.initial, initial=True)
    placed = _assign(m)
    out = [p.as_placement(m.items[k], k in m.locked, m.space.depth_mm, m.destination(p))
           for k, p in placed.items()]
    # 从对外发布的毫米中心和转角重放，而非直接信任搜索结果。
    replay = {p.item_id: m.pose(p.item_id, p.comp_id, p.center_mm, p.yaw_deg, p.support_level) for p in out}
    failures, loads = m.audit(replay)
    for k in m.items:
        m.caps[k]["used_g"] = loads.get(k, 0)
        m.caps[k]["before_g"] = source_loads.get(k, 0)
        for level, tier in m.caps[k].get("shelves", {}).items():
            tier["before_g"] = m.tier_load(m.initial, k, level)
            tier["used_g"] = m.tier_load(replay, k, level)
    balance = m.balance(replay)
    for issue in source_issues:
        issue["clearable"] = issue["code"] in CLEARABLE
    initial_bad = [f for f in source_issues if not f["clearable"]]
    moves, lines, peak = [], [], 0
    if not failures and not initial_bad:
        moves, lines, peak, success = _sequence(m, placed)
        if not success:
            failures.append({"code": "ORDER", "items": []})
    movement = replay_steps(m, replay, moves) if not failures and not initial_bad else None
    if movement and (movement["errors"] or movement["peak"] != peak):
        failures.append({"code": "REPLAY", "items": []})
        moves, lines, peak = [], [], 0
    for issues in (source_issues, failures):
        for issue in issues:
            issue["detail"] = ISSUES[issue["code"]] + " · " + " / ".join(m.names[k] for k in issue["items"])
    retained = [k for k, p in placed.items() if k not in m.locked and _same_pose(p, m.initial[k])]
    groups = defaultdict(list)
    guide = {}
    for k, it in m.items.items():
        p = placed.get(k)
        groups[m.tags[k]].append(k)
        destination = m.destination(p) if p else "待安排"
        why = (furniture_lock(it) or "保持原位") if k in m.locked else m.reasons[k]
        if not p:
            why = "没有满足条件的落位"
        elif k in m.locked:
            destination = "原位保留"
        elif k in retained:
            why = "当前位置符合用途和空间要求，无需搬动" if m.tags[k] != "待分类" else "用途待确认，未改变原位"
        elif p.parent != FLOOR:
            why += " · 同组平顶与累计载荷通过" if p.level == "top" else " · 层高、限重与正面直取通过"
        elif it.role == "object" and not it.weight_g:
            why += " · 重量未知，暂不往上叠"
        elif p.parent == FLOOR and it.role == "object" and not m.zone(p):
            why += " · 无合适承托或分区，暂落地"
        if p and p.parent in m.items and p.level in m.items[p.parent].level_groups:
            why = "按该层指定用途「" + m.level_group(p.parent, p.level) + "」 · " + why
        guide[k] = {"group": m.tags[k], "from": m.destination(m.initial[k]), "to": destination,
                    "basis": m.reasons[k], "why": why}
    blocked = bool(failures)
    metrics = {"before": m.metrics(m.initial), "after": m.metrics(placed)}
    unplaced = [k for k in m.items if k not in placed]
    audit = {
        "status": "BLOCKED" if blocked else "REVIEW" if initial_bad or (movement and movement["external"]) else "PREVIEW",
        "scope": "逐步检查承托、暂存和终态；未验证连续搬运路径、真人通行、实际承重或机械抓取。",
        "execution_authorized": False, "movement": movement,
        "groups": groups, "guide": guide, "metrics": metrics, "failures": failures, "before_issues": source_issues,
        "fixed": {k: furniture_lock(it) or ("固定障碍" if it.role == "obstacle" else "已锁定或承托固定物")
                  for k, it in m.items.items() if k in m.locked},
        "structural": [k for k, it in m.items.items() if structural(it)],
        "fixed_joins": [list(pair) for pair in m.fixed_joins(replay)],
        "engine_schema": PLAN_SCHEMA, "furniture_policy": "fixed_by_default_v1", "retained": retained,
        "floor_pads": {k: [list(xy) for xy in region] for k, (_, region) in m.floor_regions(replay).items()},
        "resting": m.foot, "support": m.caps, "envelopes": {k: e.model_dump(mode="json") for k, e in m.env.items()},
        "balance": balance,
        "suggested_zones": [z.model_dump(mode="json") for z in suggested],
        "work_pads": {k: [list(xy) for xy in pad] for k, p in replay.items() if (pad := work_pad(m.items[k], p))},
        "review_ids": [k for k in m.items if m.foot[k]["status"] not in ("CONTACT", "FIXTURE") or m.items[k].review_status == "draft"
                       or (k in balance and not balance[k]["complete"])],
    }
    checks = []
    for label, codes, info in (
        ("落位与工作范围", ("BOUNDARY", "UNPLACED"), f"已安排 {len(out)} / {len(m.items)} 件"),
        ("原位保留", ("FIXED",), f"{len(m.locked)} 件保持原位和朝向，重型家具不参与搬移"),
        ("低面多面体间距与净空", ("GAP", "COLLISION", "WORK_PAD", "ACCESS"), f"新落位水平间距 {cfg.gap_mm:g} mm；保留 {len(audit['fixed_joins'])} 对原有贴邻结构"),
        ("留空区域", ("AISLE",), f"检查 {len(m.lanes)} 个留空区，含家具和桌面物品投影"),
        ("承托关系与重量", ("FLOAT", "SUPPORT", "LOAD", "MASS", "OVERHANG", "HEIGHT_CHAIN", "REST", "PARENT", "BALANCE",
                       "LEVEL", "HEADROOM", "LEVEL_LOAD", "PULL", "LEVEL_GROUP"),
         f"高于地面 {metrics['after']['elevated']} 件 · 其中物品叠放 {metrics['after']['stacked']} 件"),
    ):
        errors = [i for i in failures if i["code"] in codes]
        checks.append(ConstraintCheck(name=label, passed=not errors, detail=errors[0]["detail"] if errors else info))
    return StoragePlan(
        strategy=cfg.strategy, gap_mm=cfg.gap_mm, lid_clearance_mm=cfg.lid_clearance_mm,
        solver_backend="用途分组 · 承托链 · 凸多面体复核", placements=out, unplaced_ids=unplaced,
        collision_count=sum(i["code"] == "COLLISION" for i in failures),
        audit=audit, constraint_checks=checks, solve_time_ms=round(1000 * (perf_counter() - start), 1),
        steps=lines or (["需先处理复核问题，未生成搬移次序。"] if blocked or initial_bad else []),
        move_steps=moves, buffer_peak_count=peak,
    )

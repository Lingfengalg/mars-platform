"""开放工作面：真实高度的部件、地面分区及竖向承托链。无顶板、隔板或隐式墙体。"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

from .poly import EPS, axes, envelope_for, part_gap, placed_parts, polygon_gap, rotate_xy, swept_parts
from .resting import check_resting_pose
from .furnishings import is_furniture
from .schemas import Placement3D, SceneItem
from .stage_planner import _active_confirmed_rules, _item_is_fixed, _needs_lid_clearance
from .support import LEVEL_NAMES, platform_xy, supported_by, top_info

FLOOR = "floor"
CLEARABLE = frozenset(("AISLE", "CLEAR_TOP", "RECLASSIFY"))
TAGS = (
    ("清洁护理", ("洗手", "清洁", "护理", "洗衣", "喷雾", "毛巾", "沐浴", "按压", "吹风", "消毒")),
    ("工具维修", ("工具", "扳手", "螺丝", "卷尺", "钳", "插排", "维修", "电钻", "零件", "工作台", "胶带")),
    ("学习办公", ("办公", "课本", "文件", "笔记", "电脑", "作业", "书", "台灯", "键盘", "画册", "椅", "文具")),
    ("饮水餐具", ("奶", "咖啡", "水壶", "水杯", "饮水", "马克杯", "餐具", "茶杯", "饮料")),
    ("行李储物", ("行李", "旅行", "收纳", "换季", "储物", "箱包")),
)
CATEGORIES = {
    "archive": "学习办公", "spanner": "工具维修", "drawers": "行李储物",
    "desk": "学习办公", "chair": "学习办公", "laptop": "学习办公", "book": "学习办公", "lamp": "学习办公",
    "workbench": "工具维修", "strip": "工具维修", "sprayer": "清洁护理", "dryer": "清洁护理",
    "suitcase": "行李储物", "crate": "行李储物", "lidded_bin": "行李储物", "mug": "饮水餐具",
}


def classify(item):
    """可解释的候选用途。没有把握就保留待分类，用户分组始终优先。"""
    if item.group:
        return item.group, "手工分组"
    if item.role == "obstacle":
        return "固定障碍", "固定保留"
    label = str(item.attributes.name.value or "")
    for group, words in TAGS:
        for word in words:
            if word in label:
                return group, "名称含「" + word + "」"
    if item.geometry.profile in CATEGORIES:
        return CATEGORIES[item.geometry.profile], "按造型建议"
    return "待分类", "未匹配用途，请指定分组"


def rect_xy(rect):
    x, y, w, d = rect
    return ((x, y), (x + w, y), (x + w, y + d), (x, y + d))


def xy_bounds(xy):
    xs, ys = zip(*xy)
    return min(xs), min(ys), max(xs), max(ys)


@dataclass
class Pose:
    key: str
    parent: str
    center: tuple
    yaw: float
    parts: tuple
    bounds: tuple
    clearance: float
    bottom: float
    top: float
    level: str = "top"

    def as_placement(self, item, locked, depth, dest):
        w, d, h = item.geometry.dims_mm
        swap = self.yaw % 180 == 90
        x, y, z = self.center
        return Placement3D(
            item_id=self.key, comp_id=self.parent, center_mm=self.center, support_level=self.level,
            dims_mm=(d, w, h) if swap else (w, d, h), rotated_90=swap, yaw_deg=self.yaw,
            fixed_in_place=locked, lid_clearance_mm=self.clearance, zone="front" if y <= depth * .55 else "back",
            stacked_on=None if self.parent == FLOOR else self.parent,
            move_instruction=f"{dest} · 中心 ({x:g}, {y:g}) mm · 底高 {self.bottom:g} mm · 转角 {self.yaw:g}°",
        )


def separated(a: Pose, b: Pose, gap):
    """高度有交叠时，AABB 只用于快速放行；细判一定按凸棱柱对。"""
    x0, y0, x1, y1 = a.bounds
    u0, v0, u1, v1 = b.bounds
    if max(x0 - u1, u0 - x1, y0 - v1, v0 - y1) >= gap - EPS:
        return True
    if a.top + a.clearance <= b.bottom + EPS or b.top + b.clearance <= a.bottom + EPS:
        return True
    return part_gap(a.parts, b.parts) >= gap - EPS


def work_pad(it, pose):
    """桌面前中部留给书写/维修。笔电可放在学习桌正中，其余储物沿侧后摆放。"""
    g = it.geometry
    if g.profile not in {"desk", "workbench"}:
        return []
    w, d, _ = g.dims_mm
    half = min(w * .23, 285.)
    points = rect_xy((-half, -d / 2, 2 * half, min(d * .46, 350.)))
    return [(pose.center[0] + x, pose.center[1] + y)
            for x, y in (rotate_xy(*p, pose.yaw) for p in points)]


def floor_pad(it, pose):
    """座前与桌下的活动空间；是整理偏好，不是对真人通行的认证。"""
    w, d, _ = it.geometry.dims_mm
    if it.geometry.profile == "chair":
        reach = min(450., d * .8)
        half, into = w * .5, 0.
    elif it.geometry.profile in {"desk", "workbench"}:
        reach = min(400., d * .65)
        half, into = min(w * .28, 315.), min(d * .48, 350.)
    else:
        reach, into, half = 0., 0., 0.
    if it.geometry.front_clearance_mm:
        # 柜门、抽屉等的正面留空由用户实量，跟随家具朝向而不是平行世界轴。
        reach, half = max(reach, it.geometry.front_clearance_mm), w / 2
    if not reach:
        return ()
    front = -d / 2
    points = rect_xy((-half, front - reach, half * 2, reach + into))
    return tuple((pose.center[0] + x, pose.center[1] + y)
                 for x, y in (rotate_xy(*p, pose.yaw) for p in points))


def overlaps_region(p, bounds, region):
    u, v, r, t = bounds
    x, y, h, b = p.bounds
    return (max(u - h, x - r, v - b, y - t) < -EPS
            and any(polygon_gap(region, xy) < -EPS for xy, _, _ in p.parts))


def pad_clear(items, base, p):
    if p.level != "top":
        return True
    if items[p.key].geometry.profile == "laptop" and items[base.key].geometry.profile == "desk":
        return True
    pad = work_pad(items[base.key], base)
    return not pad or all(polygon_gap(pad, part) >= -EPS for part, _, _ in p.parts)


def pair_margin(items, a, b, gap):
    """同一台面将电器与液体分开放，180 mm 是本示例的整理偏好，不是电气安全标准。"""
    if a.parent == FLOOR or a.parent != b.parent or a.level != b.level:
        return gap
    types = {items[k].geometry.profile for k in (a.key, b.key)}
    if types & {"sprayer", "pouch", "bottle", "can", "mug"} and types & {"dryer", "strip", "laptop", "lamp"}:
        return max(180., gap)
    return gap


def chain_for(key, poses):
    """返回直接底座至地面的所有祖先；断链或成环一律拒绝。"""
    seen = set()
    while key != FLOOR:
        if key not in poses or key in seen:
            raise ValueError("承托关系缺失或成环")
        seen.add(key)
        key = poses[key].parent
        if key != FLOOR:
            yield key


class SpaceModel:
    def __init__(self, scene, config):
        self.space = scene.space
        self.cfg = config
        self.items = {it.item_id: it for it in scene.items if it.inventory_status == "stored"}
        if (not self.space or len(self.items) != sum(it.inventory_status == "stored" for it in scene.items)
                or FLOOR in self.items or any(k != it.geometry.item_id for k, it in self.items.items())):
            raise ValueError("无效工作面、物品 ID 重复或引用不一致")
        self.rules = _active_confirmed_rules(scene.rules)
        self.tags, self.reasons, self.foot, self.caps, self.env, self.clear, self.prefs = {}, {}, {}, {}, {}, {}, {}
        self.locked = set()
        self.lanes = [z for z in self.space.zones if z.kind == "keep_clear"]
        self.zones = [z for z in self.space.zones if z.kind == "landing"]
        self.lane_regions = [(xy_bounds(rect), rect) for z in self.lanes if (rect := rect_xy(z.rect_mm))]
        self.names = {k: str(it.attributes.name.value or k) for k, it in self.items.items()}
        for k, it in self.items.items():
            self.tags[k], self.reasons[k] = classify(it)
            self.foot[k] = check_resting_pose(it)
            # 立柱等固定结构是避让体，不将它假定为靠底面自由放置的可搬散件。
            if (it.role == "obstacle" and it.review_status == "confirmed"
                    and it.geometry.comp_id_before == FLOOR):
                self.foot[k].update(status="FIXTURE", reason="ANCHORED_OBSTACLE", basis="fixed_obstacle")
            self.caps[k] = top_info(it, self.rules)
            for level in ["top", *self.caps[k].get("shelves", {})]:
                self.platform(k, level)["group"] = self.level_group(k, level)
            self.env[k] = envelope_for(it)
            self.clear[k] = _needs_lid_clearance(it, config.lid_clearance_mm, self.rules)
            self.caps[k]["clearance_mm"] = self.clear[k]
            self.prefs[k] = {r.constraint_type for r in self.rules if r.target_item_id == k}
            if _item_is_fixed(it, self.rules) or it.role == "obstacle":
                self.locked.add(k)
        self.initial = {k: self.pose(k, it.geometry.comp_id_before, it.geometry.center_before_mm, it.geometry.yaw_deg, it.geometry.support_level)
                        for k, it in self.items.items()}
        # 锁定桌上某件物品也应锁住它下面的支座，不可抽走支座再提议别的落位。
        for k in self.locked.copy():
            try:
                self.locked.update(list(chain_for(k, self.initial)))
            except ValueError:
                continue  # 由复核报告展示断链，不猜测缺失的支座。

        self.access = self.floor_regions(self.initial, only_fixed=True)

    def floor_regions(self, poses, *, only_fixed=False):
        return {k: (xy_bounds(pad), pad) for k, p in poses.items()
                if (not only_fixed or k in self.locked) and (pad := floor_pad(self.items[k], p))}

    def in_access(self, p, regions=None):
        if p.parent != FLOOR:
            return None
        # 默认桌椅活动区允许桌椅相互靠近。明确标出的正面留空则包括其它家具和设施。
        loose = (p.key not in self.locked and not is_furniture(self.items[p.key])
                 and self.items[p.key].role == "object")
        for k, (bounds, pad) in (self.access if regions is None else regions).items():
            if k == p.key or not (loose or self.items[k].geometry.front_clearance_mm):
                continue
            if overlaps_region(p, bounds, pad):
                return k
        return None

    def pose(self, k, parent, center, yaw, level="top"):
        h = self.items[k].geometry.dims_mm[2]
        bottom, top = center[2] - h / 2, center[2] + h / 2
        parts = placed_parts(self.env[k], center, yaw)
        bounds = xy_bounds(p for xy, _, _ in parts for p in xy)
        if self.clear[k]:
            reserved = tuple((xy, top, top + self.clear[k]) for xy, _, _ in parts)
            parts += reserved
        return Pose(k, parent, center, yaw, parts, bounds, self.clear[k], bottom, top, level)

    def level_group(self, key, level):
        return self.items[key].level_groups.get(level, self.tags[key])

    def platform(self, key, level="top"):
        cap = self.caps[key]
        return cap if level == "top" else cap.get("shelves", {}).get(level)

    def polygon(self, p, level="top"):
        return platform_xy(self.platform(p.key, level), p.center, p.yaw)

    def height(self, base, level):
        return base.top if level == "top" else base.bottom + self.platform(base.key, level)["height_mm"]

    def tier_load(self, poses, parent, level, *, ignore=None):
        # 层内不再叠第二层散件。未知重量不准加入，由审核单独标记。
        return sum((self.items[k].weight_g or 0.) for k, p in poses.items()
                   if p.parent == parent and p.level == level and k != ignore)

    def tier_fits(self, key, parent, level, poses):
        if level == "top":
            return True
        shelf = self.platform(parent, level)
        item = self.items[key]
        if not shelf or shelf["status"] != "eligible" or not item.weight_g:
            return False
        used = self.tier_load(poses, parent, level, ignore=key)
        return (used + item.weight_g <= shelf["max_load_g"] + EPS
                and item.geometry.dims_mm[2] + self.clear[key] + self.cfg.gap_mm <= shelf["headroom_mm"] + EPS)

    def pull_blocker(self, p, poses):
        """有顶层板按家具局部正面平移整件至全部退出，朝向与家具一致。仅校验这段直取。"""
        if p.level == "top" or p.parent not in poses:
            return None
        base = poses[p.parent]
        cy = max(rotate_xy(x-base.center[0], y-base.center[1], -base.yaw)[1]
                 for xy, _, _ in p.parts for x, y in xy)
        distance = max(0., cy + self.items[p.parent].geometry.dims_mm[1]/2 + self.cfg.gap_mm)
        swept = swept_parts(p.parts, rotate_xy(0, -distance, base.yaw))
        u, v, r, t = xy_bounds(xy for poly, _, _ in swept for xy in poly)
        if u < -EPS or v < -EPS or r > self.space.width_mm + EPS or t > self.space.depth_mm + EPS:
            return p.parent
        for other in poses.values():
            if other.key == p.key:
                continue
            x0, y0, x1, y1 = other.bounds
            gap = self.cfg.gap_mm
            if max(u-x1, x0-r, v-y1, y0-t) >= gap - EPS:
                continue
            if part_gap(swept, other.parts) < gap - EPS:
                return other.key
        return None

    def preserves_pulls(self, p, poses):
        if self.pull_blocker(p, poses):
            return False
        for other in poses.values():
            if (other.level != "top" and other.parent in poses
                    and other.bottom < p.top + p.clearance and p.bottom < other.top + other.clearance
                    and self.pull_blocker(other, {other.parent: poses[other.parent], p.key: p})):
                return False
        return True

    def within(self, p):
        x0, y0, x1, y1 = p.bounds
        return (x0 >= -EPS and y0 >= -EPS and x1 <= self.space.width_mm + EPS
                and y1 <= self.space.depth_mm + EPS and p.bottom >= -EPS)

    def in_lane(self, p):
        return any(overlaps_region(p, bounds, region) for bounds, region in self.lane_regions)

    def zone(self, p):
        x0, y0, x1, y1 = p.bounds
        candidates = [z for z in self.zones for x, y, w, d in [z.rect_mm]
                      if x0 >= x - EPS and y0 >= y - EPS and x1 <= x + w + EPS and y1 <= y + d + EPS]
        return next((z for z in candidates if self.tags[p.key] in z.groups), candidates[0] if candidates else None)

    def destination(self, p):
        if p.parent != FLOOR:
            suffix = "上" if p.level == "top" else "（" + LEVEL_NAMES[p.level] + "）"
            return self.names.get(p.parent, "承托物缺失") + suffix
        zone = self.zone(p)
        return zone.name if zone else "地面"

    def can_carry(self, key, ancestor_ids, loads, level="top"):
        child = self.items[key]
        if (child.role != "object" or is_furniture(child) or not child.weight_g or self.foot[key]["status"] != "CONTACT"
                or not ancestor_ids or len(ancestor_ids) > 2):
            return False
        if len(ancestor_ids) == 2 and self.items[ancestor_ids[-1]].role != "furniture":
            return False
        for i, base in enumerate(ancestor_ids):
            if ((level if i == 0 else "top") not in self.caps[base]["usable_levels"]
                    or self.foot[base]["status"] != "CONTACT"
                    or loads.get(base, 0) + child.weight_g > self.caps[base]["max_load_g"] + EPS):
                return False
        return True

    def balance(self, poses):
        """静态近似：把所有后代的重量和几何中心逐层传到底座，用脚点而不是顶板做倾覆检查。

        缺质量时不假定任意自重；缺底座自重时还要在不借助它的配重下检查上件。
        """
        terms = {}
        for k, p in poses.items():
            local = self.foot[k].get("centroid_mm")
            mass = self.items[k].weight_g
            if not mass or local is None:
                terms[k] = None
                continue
            dx, dy = rotate_xy(*local[:2], p.yaw)
            terms[k] = (mass, mass * (p.center[0] + dx), mass * (p.center[1] + dy))
        totals, skipped = {}, set()
        for k in poses:
            try:
                bases = list(chain_for(k, poses))
            except ValueError:
                continue
            for j in bases:
                if j not in totals:
                    totals[j] = list(terms[j] or (0., 0., 0.))
                    if not terms[j]:
                        skipped.add(j)
                if terms[k]:
                    for i, value in enumerate(terms[k]):
                        totals[j][i] += value
                else:
                    skipped.add(j)
        result = {}
        for key, (mass, mx, my) in totals.items():
            p = poses[key]
            foot = self.foot[key].get("hull_mm") or []
            margin = None
            if mass and len(foot) >= 3:
                x, y = rotate_xy(mx / mass - p.center[0], my / mass - p.center[1], -p.yaw)
                margin = min(nx * (u - x) + ny * (v - y) for (u, v), (nx, ny) in zip(foot, axes(foot)))
            result[key] = {"total_known_g": round(mass, 3), "complete": key not in skipped,
                           "margin_mm": None if margin is None else round(margin, 3)}
        return result

    def stable_with(self, poses, p):
        if p.parent == FLOOR:
            return p.level == "top"
        if not self.tier_fits(p.key, p.parent, p.level, poses):
            return False
        trial = {**poses, p.key: p}
        balance = self.balance(trial)
        for j in chain_for(p.key, trial):
            result = balance.get(j)
            if not result or (result["margin_mm"] or 0) <= .05:
                return False
            if not result["complete"] and result["margin_mm"] < 10:
                return False
            if (result["total_known_g"] - (self.items[j].weight_g or 0)
                    > (self.items[j].max_load_g or 0) + EPS):
                return False
        return True

    def fixed_joins(self, poses):
        """原本就在一起的固定家具或柱体不能为新增间距拆开；仍禁止任何实体穿插。"""
        fixtures = [p for k, p in poses.items() if k in self.locked and p.parent == FLOOR
                    and (is_furniture(self.items[k]) or self.items[k].role == "obstacle")
                    and p == self.initial[k]]
        return [(a.key, b.key) for a, b in combinations(fixtures, 2)
                if not separated(a, b, self.cfg.gap_mm) and separated(a, b, 0)]

    def audit(self, poses, *, initial=False):
        """不采用搜索时的占位/载荷缓存，逐件重算边界、净空、相交、支撑与累计载荷。"""
        issues, loads = [], {}
        gap = 0 if initial else self.cfg.gap_mm
        access = self.floor_regions(poses) if not initial else {}

        def flag(code, *keys):
            issues.append({"code": code, "items": list(keys)})

        for k, it in self.items.items():
            if k not in poses:
                flag("UNPLACED", k)
                continue
            p = poses[k]
            if not self.within(p):
                flag("BOUNDARY", k)
            if self.in_lane(p):
                flag("AISLE", k)
            if blocked := self.in_access(p, access):
                flag("ACCESS", k, blocked)
            if self.foot[k]["status"] == "UNSTABLE":
                flag("REST", k)
            if k in self.locked and (p.center, p.yaw, p.parent, p.level) != (
                    it.geometry.center_before_mm, it.geometry.yaw_deg, it.geometry.comp_id_before, it.geometry.support_level):
                flag("FIXED", k)
            if p.parent == FLOOR:
                if p.level != "top":
                    flag("LEVEL", k)
                if abs(p.bottom) > .05:
                    flag("FLOAT", k)
                continue
            try:
                chain = list(chain_for(k, poses))
            except ValueError:
                flag("PARENT", k)
                continue
            base = poses[p.parent]
            platform = self.platform(base.key, p.level)
            if not platform:
                flag("LEVEL", k, p.parent)
                continue
            if abs(p.bottom - self.height(base, p.level)) > .05:
                flag("FLOAT", k)
            cap = self.polygon(base, p.level)
            unloading = initial and bool(platform.get("unload_only_mm"))
            if unloading:
                cap = platform_xy({"polygon_mm": platform["unload_only_mm"]}, base.center, base.yaw)
                flag("CLEAR_TOP", k, p.parent)
            assigned = self.items[p.parent].level_groups.get(p.level)
            if assigned and assigned != self.tags[k]:
                flag("RECLASSIFY" if initial else "LEVEL_GROUP", k, p.parent)
            if base.level != "top":
                flag("HEIGHT_CHAIN", k, p.parent)
            if p.level != "top":
                if p.top - p.bottom + p.clearance + gap > platform["headroom_mm"] + EPS:
                    flag("HEADROOM", k, p.parent)
                if self.tier_load(poses, p.parent, p.level) > (platform["max_load_g"] or 0) + EPS:
                    flag("LEVEL_LOAD", k, p.parent)
                if not initial and (blocker := self.pull_blocker(p, poses)):
                    flag("PULL", k, blocker)
            if not initial and not pad_clear(self.items, base, p) and k not in self.locked:
                flag("WORK_PAD", k, p.parent)
            if (it.role != "object" or is_furniture(it) or self.foot[k]["status"] != "CONTACT"
                    or (platform["status"] != "eligible" and not unloading)
                    or self.foot[base.key]["status"] != "CONTACT"):
                flag("SUPPORT", k, p.parent)
            elif not supported_by(cap, p.parts, max(2., min(gap, 12.))):
                flag("OVERHANG", k, p.parent)
            if len(chain) > 2 or (len(chain) == 2 and self.items[chain[-1]].role != "furniture"):
                flag("HEIGHT_CHAIN", k)
            if not it.weight_g:
                flag("MASS", k)
            else:
                for ancestor in chain:
                    loads[ancestor] = loads.get(ancestor, 0) + it.weight_g
        for k, load in loads.items():
            if load > (self.items[k].max_load_g or 0) + EPS:
                flag("LOAD", k)
        for k, result in self.balance(poses).items():
            if (result["margin_mm"] or 0) <= .05 or (not result["complete"] and result["margin_mm"] < 10):
                flag("BALANCE", k)
        joints = set() if initial else set(self.fixed_joins(poses))
        for a, b in combinations(poses.values(), 2):
            if (a.key, b.key) in joints:
                continue
            needed = gap if initial else pair_margin(self.items, a, b, gap)
            if not separated(a, b, needed):
                flag("COLLISION" if not separated(a, b, 0) else "GAP", a.key, b.key)
        return issues, loads

    def metrics(self, poses):
        loose = sum(p.parent == FLOOR and self.items[k].role == "object" and
                    max(self.items[k].geometry.dims_mm) < 500 for k, p in poses.items())
        grouped = 0
        for k, p in poses.items():
            z = self.zone(p)
            if (z and self.tags[k] in z.groups) or (
                    p.parent in self.items and self.level_group(p.parent, p.level) == self.tags[k] and self.tags[k] != "待分类"):
                grouped += 1
        return {"loose_small": loose, "grouped": grouped, "in_lane": sum(self.in_lane(p) for p in poses.values()),
                "elevated": sum(p.parent != FLOOR for p in poses.values()),
                "stacked": sum(p.parent in self.items and self.items[p.parent].role == "object" for p in poses.values())}

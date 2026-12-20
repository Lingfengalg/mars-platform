"""从已登记家具推断用途区，优先使用原有工作面。分区不反过来决定家具位置。"""

from collections import defaultdict
from math import sqrt

from .furnishings import is_furniture
from .schemas import Zone


def _subtract(areas, rect):
    u, v, a, b = rect
    result = []
    for x, y, dx, dy in areas:
        l, r = max(u, x), min(u + a, x + dx)
        f, t = max(v, y), min(v + b, y + dy)
        if r <= l or t <= f:
            result.append((x, y, dx, dy))
            continue
        result.extend(p for p in ((x, y, l - x, dy), (r, y, x + dx - r, dy),
                                  (l, y, r - l, f - y), (l, t, r - l, y + dy - t))
                      if min(p[2:]) >= 50)
    return result


def _station_zone(r, obstacles, bounds, pad):
    """只裁掉外沿，不把原有桌子挤出自己的分区；被通道穿过时交给冲突报告。"""
    w, d = bounds
    l, f, h, b = r
    left, front = max(0., l - pad), max(0., f - pad)
    right, back = min(w, h + pad), min(d, b + pad)
    for x, y, a, c in obstacles:
        if x + a <= left or y + c <= front or x >= right or y >= back:
            continue
        if x + a <= l:
            left = max(left, x + a)
        elif x >= h:
            right = min(right, x)
        elif y + c <= f:
            front = max(front, y + c)
        elif y >= b:
            back = min(back, y)
        else:
            return None
    if min(right - left, back - front) < 50:
        return None
    return left, front, right - left, back - front


def suggested_zones(m):
    """围绕原位桌子、工作台、置物车等分配软分区，剩余用途小范围聚合。"""
    allocation, anchors, other = defaultdict(float), [], {}
    for k, it in m.items.items():
        tag = m.tags[k]
        if it.role == "obstacle" or (tag == "待分类" and not it.level_groups):
            continue
        g = it.geometry
        x, y, _ = g.dims_mm
        if is_furniture(it):
            if (k in m.locked and g.profile != "chair"
                    and (m.caps[k]["polygon_mm"] or m.caps[k]["usable_levels"])):
                anchors.append(k)
            continue
        allocation[tag] += (x + 70) * (y + 70)
        # 没有工作台时锚定该组占地最大的现有物件，不机械地向空地中央集中。
        if tag not in other or x * y > other[tag][0]:
            other[tag] = x * y, m.initial[k]
    w, d = m.space.width_mm, m.space.depth_mm
    reserved = [z.rect_mm for z in m.lanes]
    zones = []
    limit = min(20, 40 - len(m.lanes))
    anchored = set()
    identifiers = {z.zone_id for z in m.lanes}

    def zone(group, rect, groups=None):
        i = len(zones)
        while f"auto_{i}" in identifiers:
            i += 1
        identifiers.add(f"auto_{i}")
        zones.append(Zone(zone_id=f"auto_{i}", name=group + "区", groups=groups or [group], rect_mm=rect))
        reserved.append(rect)

    for k in anchors:
        group = m.tags[k]
        if len(zones) >= limit:
            break
        neighbours = [(x, y, u - x, v - y) for j in anchors if j != k
                      for x, y, u, v in [m.initial[j].bounds]]
        uses = list(dict.fromkeys(m.level_group(k, level) for level in m.caps[k]["usable_levels"]
                                  if m.level_group(k, level) != "待分类")) or [group]
        pad = min(330, max(150, sqrt(sum(allocation[tag] for tag in uses)) / 3))
        rect = _station_zone(m.initial[k].bounds, [*reserved, *neighbours], (w, d), pad)
        if rect is not None:
            zone(group if group != "待分类" else uses[0], rect, uses)
            anchored.update(uses)

    areas = [(0, 0, w, d)]
    for rect in reserved:
        areas = _subtract(areas, rect)
    for group, size in sorted(allocation.items(), key=lambda a: (-a[1], a[0])):
        if group in anchored or group not in other or not areas or len(zones) >= limit:
            continue
        anchor = other[group][1]
        cx, cy, _ = anchor.center
        x0, y0, x1, y1 = anchor.bounds
        width = max(350, x1 - x0 + 60, sqrt(size * 2.2))
        depth = max(300, y1 - y0 + 60, sqrt(size * 1.3))

        def quality(r):
            x, y, dx, dy = r
            full = dx >= x1 - x0 and dy >= y1 - y0
            inside = x0 >= x and y0 >= y and x1 <= x + dx and y1 <= y + dy
            area = min(dx, width) * min(dy, depth)
            close = max(0, x - cx, cx - x - dx)**2 + max(0, y - cy, cy - y - dy)**2
            return full, inside, area, -close

        x, y, dx, dy = max(areas, key=quality)
        width, depth = min(dx, width), min(dy, depth)
        left = min(x + dx - width, max(x, cx - width / 2))
        front = min(y + dy - depth, max(y, cy - depth / 2))
        rect = (left, front, width, depth)
        zone(group, rect)
        areas = _subtract(areas, rect)
    return zones

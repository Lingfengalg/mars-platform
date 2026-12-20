"""低面数复合多面体。局部网格切片后作外接凸棱柱，而非内接轮廓；矩形只作粗筛。"""

from __future__ import annotations

from functools import lru_cache
from math import cos, hypot, radians, sin

import numpy as np

from .schemas import PolyEnvelope, Prism

EPS = 1e-6
DIAGONALS = ((1, 1), (-1, 1), (-1, -1), (1, -1))
AXES = ((1, 0), (0, 1), (1, 1), (1, -1))


def area(xy):
    return 0.5 * abs(sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(xy, xy[1:] + xy[:1])))


def clip(xy, a, b, limit):
    """半平面 a*x + b*y <= limit。"""
    out = []
    for p, q in zip(xy, xy[1:] + xy[:1]):
        u, v = (a * x + b * y - limit for x, y in (p, q))
        if u <= EPS:
            out.append(p)
        if (u < -EPS and v > EPS) or (u > EPS and v < -EPS):
            t = u / (u - v)
            out.append((p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])))
    return out


def _hull(points):
    return _from_bounds(*_bounds(points))


def _volume(parts):
    return sum(area(p.xy) * (p.z1 - p.z0) for p in parts)


def _bundle(parts, basis, dims):
    return PolyEnvelope(parts=parts, basis=basis, volume_mm3=_volume(parts),
                        box_mm3=float(np.prod(dims)), facets=sum(len(p.xy) + 2 for p in parts))


def guard(dims, basis="guard"):
    half = np.asarray(dims) / 2
    return _bundle([_hull_corners(half)], basis, dims)


def _hull_corners(half):
    x, y, z = half
    return Prism(xy=[(-x, -y), (x, -y), (x, y), (-x, y)], z0=-z, z1=z)


def _bounds(points):
    """每个分片只保留五个方向的极值；合并相邻分片等同于对全部点重新拟合。"""
    if not len(points):
        return np.full(5, np.inf), np.full(5, -np.inf)
    rays = np.column_stack((points, points[:, 0] + points[:, 1], points[:, 0] - points[:, 1]))
    return rays.min(0), rays.max(0)


def _from_bounds(lo, hi):
    if np.min(hi[:3] - lo[:3]) <= EPS:
        return None
    x0, y0, z0 = lo[:3]
    x1, y1, z1 = hi[:3]
    polygon = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    for (a, b), bound in zip(DIAGONALS, (hi[3], -lo[4], -lo[3], hi[4])):
        polygon = clip(polygon, a, b, bound)
    if len(polygon) < 3 or area(polygon) < EPS:
        return None
    return Prism(xy=polygon, z0=z0, z1=z1)


def _slices(points, edges, axis, bins=10):
    """分片不得仅按顶点分桶；跨越切面的三角形还会在截面处有新的极点。

    边端点无需再采密点。平行边在所属片内由端点约束。所有备选切法共用 9 道截痕。
    """
    coords = points[:, axis]
    levels = np.linspace(coords.min(), coords.max(), bins + 1)
    a, b = edges
    lower = np.minimum(a[:, axis], b[:, axis])
    upper = np.maximum(a[:, axis], b[:, axis])
    spans = []
    prev = np.empty((0, 3))
    for left, right in zip(levels, levels[1:]):
        cross = (lower < right) & (upper > right)
        u, v = a[cross], b[cross]
        t = (right - u[:, axis]) / (v[:, axis] - u[:, axis])
        cut = u + t[:, None] * (v - u)
        inside = points[(coords >= left) & (coords <= right)]
        spans.append(_bounds(np.vstack((prev, inside, cut))))
        prev = cut
    # 评估所有连续区间的凸包；独立计算每片，分割边界的截面同时归相邻片所有。
    table = {}
    for i in range(bins):
        low, high = spans[i]
        for j in range(i + 1, bins + 1):
            low = np.minimum(low, spans[j - 1][0])
            high = np.maximum(high, spans[j - 1][1])
            table[i, j] = _from_bounds(low, high)
    for a in range(1, bins):
        yield [table[0, a], table[a, bins]]
        for b in range(a + 1, bins):
            yield [table[0, a], table[a, b], table[b, bins]]


def fit_envelope(vertices, triangles, *, extra=None, details=None, dims=None, basis="surface", components=()):
    """每个样本与每个高、低精度三角面均受保护。选择节约足够体积的少量轴向分片。"""
    xyz = np.asarray(vertices, dtype=np.float64)
    faces = np.asarray(triangles, dtype=int)
    if components:
        parts, start = [], 0
        for end in components:
            p = _hull(xyz[start:end])
            if p is None:
                break
            parts.append(p)
            start = end
        if start == len(xyz) and len(parts) <= 24:
            return _bundle(parts, "components", dims)
    if details is not None:
        detail_xyz, detail_faces = details
        faces = np.vstack([faces, np.asarray(detail_faces) + len(xyz)])
        xyz = np.vstack((xyz, detail_xyz))
    if extra is not None:
        xyz = np.vstack((xyz, extra))
    if dims is None:
        dims = np.ptp(xyz, axis=0)
    outer = _hull(xyz)
    if outer is None:
        return guard(dims)
    best = [outer]
    initial = _volume(best)
    if len(xyz) < 6:
        return _bundle(best, basis, dims)
    # 最多三片；每多一片需节省至少初始体积的 3%，避免用很多切层冒充低模。
    if initial < EPS:
        return guard(dims)
    pairs = faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    edges = xyz[pairs[:, 0]], xyz[pairs[:, 1]]
    price = initial * .03
    score = initial + price
    for axis in range(3):
        for parts in _slices(xyz, edges, axis):
            if None in parts:
                continue
            new_score = _volume(parts) + price * len(parts)
            if new_score < score:
                score, best = new_score, parts
    return _bundle(best, basis, dims)


def contains_points(envelope: PolyEnvelope, points, eps=1e-5):
    xyz = np.asarray(points)
    inside = np.zeros(len(xyz), dtype=bool)
    for part in envelope.parts:
        keep = (xyz[:, 2] >= part.z0 - eps) & (xyz[:, 2] <= part.z1 + eps)
        for (x, y), (u, v) in zip(part.xy, part.xy[1:] + part.xy[:1]):
            keep &= ((u - x) * (xyz[:, 1] - y) - (v - y) * (xyz[:, 0] - x) >= -eps * hypot(u - x, v - y))
        inside |= keep
    return inside


@lru_cache(maxsize=384)
def _profile_envelope(profile, dims, spec=None):
    from .object_models import profile_vertices, template
    m = template(profile)
    vertices = profile_vertices(profile, dims, spec)
    return fit_envelope(vertices, m.triangles, dims=dims, basis="profile", components=m.component_ends)


def envelope_for(item):
    g = item.geometry
    if g.surface is not None:
        mesh = g.surface
        if not mesh.envelope:
            mesh.envelope = fit_envelope(mesh.vertices_mm, mesh.triangles, dims=g.dims_mm,
                                         extra=mesh.preview_mm or None)
        if abs(mesh.envelope.box_mm3 - np.prod(g.dims_mm)) > max(0.1, np.prod(g.dims_mm) * 1e-6):
            # 用户另报了比文件更大的突出部件，不能把未建模部件当成空位。
            return guard(g.dims_mm)
        return mesh.envelope
    if g.profile:
        return _profile_envelope(g.profile, g.dims_mm, g.rack_mm)
    return guard(g.dims_mm, "legacy_dimensions")


def rotate_xy(x, y, yaw):
    if yaw % 360 == 0:
        return x, y
    if yaw % 360 == 90:
        return -y, x
    a = radians(yaw)
    return cos(a) * x - sin(a) * y, sin(a) * x + cos(a) * y


def placed_parts(envelope, center, yaw=0):
    cx, cy, cz = center
    return tuple((tuple((x + cx, y + cy) for x, y in (rotate_xy(*pt, yaw) for pt in prism.xy)),
                  prism.z0 + cz, prism.z1 + cz) for prism in envelope.parts)


def axes(xy):
    for (x, y), (u, v) in zip(xy, xy[1:] + xy[:1]):
        length = hypot(u - x, v - y)
        if length > 1e-9:
            yield (v - y) / length, (x - u) / length


def polygon_gap(a, b):
    """任一法向上的分离距离是实际水平距离的下界；间距判定取保守值。"""
    best = -float("inf")
    for origin, target in ((a, b), (b, a)):
        for (x, y), (nx, ny) in zip(origin, axes(origin)):
            gap = min(nx * (u - x) + ny * (v - y) for u, v in target)
            best = max(best, gap)
    return best


def part_gap(a, b):
    """高度相交的棱柱对需逐一分离，不能只检测最大宽深矩形。"""
    distance = float("inf")
    for axy, bottom, top in a:
        for bxy, z0, z1 in b:
            if min(top, z1) - max(bottom, z0) <= EPS:
                continue
            distance = min(distance, polygon_gap(axy, bxy))
    return distance


def within_polygon(container, xy, margin=0.):
    return all(nx * (u - x) + ny * (v - y) <= EPS - margin
               for (x, y), (nx, ny) in zip(container, axes(container)) for u, v in xy)


def swept_parts(parts, shift):
    """水平直线平移所扫过的凸棱柱：对端点集合求凸包，不放大成整件长方体。"""
    dx, dy = shift
    result = []
    for xy, z0, z1 in parts:
        points = sorted(set(xy) | {(x + dx, y + dy) for x, y in xy})

        def chain(values):
            path = []
            for x, y in values:
                while len(path) >= 2:
                    (a, b), (c, d) = path[-2:]
                    if (c - a)*(y - b) - (d - b)*(x - a) > 0:
                        break
                    path.pop()
                path.append((x, y))
            return path[:-1]

        hull = tuple(chain(points) + chain(reversed(points)))
        result.append((hull, z0, z1))
    return tuple(result)

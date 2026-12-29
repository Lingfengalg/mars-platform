"""按平移批量排除不合格落点。入选落点仍以原始世界坐标的逐件复核为准。"""

from __future__ import annotations

import numpy as np

from .poly import EPS, axes, rotate_xy
from .space_geometry import FLOOR, pair_margin, work_pad


def _halfplanes(vertices):
    poly = np.asarray(vertices, dtype=float)
    normals = np.asarray(list(axes(vertices)), dtype=float)
    return normals, (normals * poly).sum(axis=1)


def _inside(cap, parts, margin, offsets):
    """只接受全部凸部件在台面内侧的平移量，含边距。"""
    normals, levels = _halfplanes(cap)
    points = np.array([xy for poly, _, _ in parts for xy in poly])
    limit = levels - margin - (points @ normals.T).max(axis=0)
    return (offsets @ normals.T <= limit + 2 * EPS).all(axis=1)


def _conflict(relative, stationary, gap, offsets):
    """沿两多边形的所有外法线测试。两者中心之差变化时，投影上下限只作线性平移。"""
    a, h = _halfplanes(relative)
    b, r = _halfplanes(stationary)
    normals = np.vstack((a, -b))
    limits = np.concatenate(((np.asarray(stationary) @ a.T).min(axis=0) - h,
                             (np.asarray(relative) @ b.T).min(axis=0) - r))
    return (offsets @ normals.T > limits - gap + 2 * EPS).all(axis=1)


def filter_sites(m, key, parent, poses, relevant, cap, bottom_z, local_frame, margin, level, options):
    """对同转角的落点共用一次投影，保留原排序。只加速拥挤场景，不改变精检和搬移验证。"""
    if len(options) < 24:
        return options
    ox, oy, base_yaw = local_frame
    valid = np.ones(len(options), dtype=bool)
    by_yaw = {}
    for i, (_, yaw, x, y) in enumerate(options):
        dx, dy = rotate_xy(x, y, base_yaw)
        by_yaw.setdefault(yaw, []).append((i, ox + dx, oy + dy))
    for yaw, values in by_yaw.items():
        ids = np.asarray([v[0] for v in values], dtype=int)
        offsets = np.asarray([v[1:] for v in values])
        z = bottom_z + m.items[key].geometry.dims_mm[2] / 2
        origin = m.pose(key, parent, (0., 0., z), (base_yaw + yaw) % 360, level)
        left, front, right, back = origin.bounds
        keep = _inside(cap, origin.parts, margin, offsets) if cap else np.ones(len(values), dtype=bool)
        regions = list(m.lane_regions)
        if parent == FLOOR:
            if m.items[key].role == "object":
                regions.extend(m.access.values())
        elif level == "top" and not (m.items[key].geometry.profile == "laptop" and m.items[parent].geometry.profile == "desk"):
            if pad := work_pad(m.items[parent], poses[parent]):
                regions.append((poses[parent].bounds, pad))
        targets = [(bounds, [(region, -np.inf, np.inf)], 0.) for bounds, region in regions]
        targets.extend((p.bounds, p.parts, pair_margin(m.items, origin, p, m.cfg.gap_mm)) for p in relevant)
        xs, ys = offsets.T
        for (u, v, r, t), fixed_parts, gap in targets:
            if not np.any(keep):
                break
            test = (keep & (xs + right > u - gap) & (xs + left < r + gap)
                    & (ys + back > v - gap) & (ys + front < t + gap))
            if not np.any(test):
                continue
            sample = offsets[test]
            rejected = np.zeros(len(sample), dtype=bool)
            for poly, bottom, top in origin.parts:
                for other, low, high in fixed_parts:
                    if min(top, high) - max(bottom, low) > EPS:
                        rejected |= _conflict(poly, other, gap, sample)
                if rejected.all():
                    break
            keep[test] = ~rejected
        valid[ids] = keep
    return [option for option, ok in zip(options, valid) if ok]

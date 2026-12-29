"""共享三维表面上的跨视角同号。无可复核连接时宁可留片段，不按同色或物体中心距离合并。"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

import numpy as np

from .capture import Capture
from .fragments import Layer, fragments
from .interfaces import interfaces


@dataclass
class Track:
    key: int
    nodes: list
    points: np.ndarray
    color: np.ndarray
    views: set
    flags: list[str]

    @property
    def extent(self):
        return np.ptp(np.percentile(self.points, [.4, 99.6], axis=0), axis=0)


@dataclass
class Association:
    layers: list[Layer]
    tracks: list[Track]
    maps: list[np.ndarray]
    core_maps: list[np.ndarray]
    links: list[tuple]
    uncertain: set
    planes: list


def projection(xyz, f):
    """先检查像素中心在画面内、在相机前方，再量化到最近像素；禁止把越界投影夹到画边。"""
    u, v, z = f.cam.project(xyz)
    h, w = f.depth_mm.shape
    ok = (z > 0) & (u >= 0) & (u <= w-1) & (v >= 0) & (v <= h-1)
    ids = np.flatnonzero(ok)
    x, y = np.rint(u[ids]).astype(int), np.rint(v[ids]).astype(int)
    take = f.valid[y, x]
    return ids[take], x[take], y[take], z[ids[take]]


def _overlaps(layers, count, noise):
    # 核心像素反查后投到另一个视角。只有光轴深度相符才投票；被挡住不是负例。
    votes = np.zeros((count+1, count+1), dtype=np.int32)
    relaxed = np.zeros_like(votes)
    for source in layers:
        if not source.fragments:
            continue
        pts = np.vstack([part.xyz for part in source.fragments])
        ids = np.repeat([p.idx for p in source.fragments], [len(p.xyz) for p in source.fragments])
        for target in layers:
            if target is source or not target.fragments:
                continue
            f = target.frame
            i, x, y, z = projection(pts, f)
            band = 2*noise + np.minimum(5., z/f.cam.intrinsics[0])
            keep = np.abs(f.depth_mm[y, x]-z) < band
            a = ids[i[keep]]
            for target_ids, out in ((target.core, votes), (target.ids, relaxed)):
                b = target_ids[y[keep], x[keep]]
                np.add.at(out, (a, b), 1)
    return votes, relaxed


def _edges(parts, votes, relaxed, *, allow_cross_level=False):
    edges = []
    for a, b in combinations(parts.values(), 2):
        if a.frame == b.frame or (not allow_cross_level and a.level != b.level):
            continue
        i, j = a.idx, b.idx
        forward, back = int(votes[i, j]), int(votes[j, i])
        loose = int(relaxed[i, j] + relaxed[j, i])
        both = forward + back
        support = both / min(len(a.xyz), len(b.xyz))
        if both >= 6 and (both >= 22 or support >= .055) and (
                min(forward, back) >= 2 or both >= 24 or loose >= 15 and support >= .4):
            edges.append((float(np.sqrt(both) * min(1, support)), i, j, both))
    return sorted(edges, reverse=True)


def _resolve(parts, edges):
    groups = {i: {i} for i in parts}
    owner = {i: i for i in parts}
    uncertain = set()
    used = []
    for _, i, j, n in edges:
        a, b = owner[i], owner[j]
        if a == b:
            used.append((i, j, n))
            continue
        # 一帧内两个明确区分的实例不得因另一帧粘连而变成同一 ID。
        local = {parts[u].frame: parts[u].mask_no for u in groups[a] if parts[u].mask_no}
        if any(parts[u].frame in local and local[parts[u].frame] != parts[u].mask_no for u in groups[b]):
            uncertain.update(groups[a] | groups[b])
            continue
        for u in groups[b]:
            owner[u] = a
        groups[a].update(groups.pop(b))
        used.append((i, j, n))
    return list(groups.values()), used, uncertain


def associate(cap: Capture, erode_px=1, *, use_levels=True, allow_cross_level=False):
    """保留同层关联基线。#15 跨层实验只放宽候选边，保留平面、同帧约束及复核标记。"""
    if type(allow_cross_level) is not bool:
        raise TypeError("allow_cross_level must be a boolean")
    cap.validate()
    planes = interfaces(cap) if use_levels else []
    layers = fragments(cap, erode_px, planes)
    parts = {p.idx: p for layer in layers for p in layer.fragments}
    votes, relaxed = _overlaps(layers, len(parts), cap.noise_mm)
    if allow_cross_level:
        edges = _edges(parts, votes, relaxed, allow_cross_level=True)
    else:
        # Frozen replay adapters also use the original three-argument hook.
        edges = _edges(parts, votes, relaxed)
    groups, links, uncertain = _resolve(parts, edges)
    result = []
    for ids in groups:
        nodes = [parts[i] for i in sorted(ids)]
        views = {p.frame for p in nodes}
        pts = np.vstack([p.xyz for p in nodes])
        if len(pts) < 18 or len(views) == 1 and len(pts) < 80:
            continue
        flags = []
        if len({p.level for p in nodes}) > 1:
            # possible_stacks must not infer physical support from a mixed track.
            flags.append("mixed_level_unverified")
        if len(views) == 1:
            flags.append("single_view")
        if len(pts) < 150:
            flags.append("small_patch")
        if ids & uncertain:
            flags.append("mask_conflict")
        color = np.median([p.color for p in nodes], axis=0)
        result.append(Track(0, nodes, pts, color, views, flags))
    # 先按空间位置编号，不依赖掩码编号、输入顺序或颜色。不是跨采集批次的永久身份。
    result.sort(key=lambda tr: tuple(np.median(tr.points, axis=0)))
    table = np.zeros(len(parts)+1, np.int32)
    for key, tr in enumerate(result, 1):
        tr.key = key
        table[[p.idx for p in tr.nodes]] = key
    return Association(layers, result, [table[v.ids] for v in layers], [table[v.core] for v in layers],
                       links, uncertain, planes)

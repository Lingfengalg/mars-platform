"""遮挡是有方向、有视角的观测关系；不把「挡住」说成「压在上面」。"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .identity import Association, projection
from .interfaces import distinct_planes


@dataclass
class Evidence:
    # key 为被挡的物体 ID，值为其在本视角被挡住、但在其他视角确实观测到的点的像素投影。
    ghosts: dict[int, np.ndarray]
    edges: list[dict]
    visible: dict[int, int]


def occlusions(cap, assoc: Association):
    records = []
    for k, frame in enumerate(cap.frames):
        ids, core = assoc.maps[k], assoc.core_maps[k]
        h, w = ids.shape
        ghosts, edges = {}, []
        visible = {int(j): int(n) for j, n in enumerate(np.bincount(ids.ravel())) if n and j}
        for track in assoc.tracks:
            others = [p.xyz for p in track.nodes if p.frame != k]
            if not others:
                continue
            _, x, y, z = projection(np.vstack(others), frame)
            # 同一像素只记一次离相机最近的复投点，避免重复视角或多面结构重复计数。
            nearest = np.full(h*w, np.inf, np.float32)
            np.minimum.at(nearest, y*w+x, z)
            delta = nearest.reshape(h, w) - frame.depth_mm
            behind = (np.isfinite(delta) & (delta > 3*cap.noise_mm) & frame.valid
                      & (ids != track.key) & (ids > 0))
            if not behind.any():
                continue
            hidden = np.zeros_like(behind)
            for front in np.unique(ids[behind]):
                inside = behind & (core == front)
                count = int(inside.sum())
                if count < 10:
                    continue
                mask = behind & (ids == front)
                hidden |= mask
                edges.append({"front": int(front), "back": track.key,
                              "support_px": count, "projected_px": int(mask.sum()),
                              "surface_delta_mm": round(float(np.median(delta[inside])), 1)})
            if hidden.any():
                ghosts[track.key] = np.flatnonzero(hidden)
        edges.sort(key=lambda e: (-e["support_px"], e["front"], e["back"]))
        records.append(Evidence(ghosts, edges, visible))
    return records


def possible_stacks(cap, assoc: Association):
    """跨视角水平片 + 两物的高程和关联点。只报可能的上下关系，不据此授予承托。"""
    links = []
    for bit, plane in distinct_planes(assoc.planes, cap.noise_mm):
        bases, children = [], []
        for t in assoc.tracks:
            if len(t.views) < 2 or t.flags:
                continue
            z = t.points[:, 2]
            level = t.nodes[0].level & (1 << bit)
            if level and np.percentile(z, 2) < plane.height + max(12., 3*cap.noise_mm):
                children.append(t)
            elif not level and abs(np.percentile(z, 97)-plane.height) <= max(3., cap.noise_mm):
                # 同高不同位置不能串成上下关系。
                near = t.points[np.abs(z-plane.height) < cap.noise_mm, :2]
                if len(near) < 25:
                    continue
                lo = plane.polygon.min(axis=0)-cap.noise_mm
                hi = plane.polygon.max(axis=0)+cap.noise_mm
                inside = np.all((near >= lo) & (near <= hi), axis=1)
                if inside.mean() >= .75:
                    bases.append(t)
        if len(bases) == 1:
            links.extend({"base": bases[0].key, "top": tr.key, "level_mm": round(plane.height, 1),
                          "views": plane.views} for tr in children)
    return links

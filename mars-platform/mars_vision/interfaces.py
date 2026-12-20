"""用多个方向看见的水平台阶划分层次。只作分件线索；不是承重证明，也不补成实心板。"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class Interface:
    height: float
    polygon: np.ndarray
    views: int
    above: int


def _samples(cap):
    patches, sources, all_points = [], [], []
    for idx, f in enumerate(cap.frames):
        z = f.world[..., 2]
        valid = cap.in_region(f.world) & (z > 2 * cap.noise_mm)
        all_points.append(f.world[valid][::3])
        # 在世界坐标量切面法向；竖直瓶壁上的等高环不能被错当一层板。
        # 跨几个像素取中心差，逐侧核对三维跳变，避免把深度断层两边连起来。
        flat = valid.copy()
        tangents = []
        step = 2 if cap.noise_mm < 4. else 3
        for axis in (0, 1):
            left, right = np.roll(f.world, step, axis=axis), np.roll(f.world, -step, axis=axis)
            for side in (left, right):
                flat &= (np.abs(side[..., 2] - z) <= cap.noise_mm*1.5)
                flat &= np.sum((side - f.world)**2, axis=-1) < 32**2
            tangents.append(right-left)
        normal = np.cross(*tangents)
        flat &= np.abs(normal[..., 2]) > .92*np.linalg.norm(normal, axis=-1)
        flat[:step] = flat[-step:] = False
        flat[:, :step] = flat[:, -step:] = False
        patches.append(f.world[flat])
        sources.append(np.full(flat.sum(), idx))
    return np.vstack(patches), np.concatenate(sources), np.vstack(all_points)


def _canvas(cap):
    pitch = max(3., .5*cap.cell_mm)
    size = tuple((np.ceil(np.array(cap.extent_mm[:2])[::-1]/pitch)+1).astype(int))
    return pitch, size


def _inside(hull, size, pitch, dilation=2):
    mask = np.zeros(size, np.uint8)
    cv2.fillConvexPoly(mask, np.rint(hull/pitch).astype(np.int32), 1)
    return cv2.dilate(mask, np.ones((3, 3), np.uint8), iterations=dilation)


def _indices(pts, pitch):
    return np.rint(pts[:, :2]/pitch).astype(np.int32).T


def interfaces(cap):
    if len(cap.frames) < 2:
        return []
    pts, sources, all_pts = _samples(cap)
    if len(pts) < 100:
        return []
    pitch, size = _canvas(cap)
    radius = int(np.ceil(cap.noise_mm))
    bins = np.rint(pts[:, 2]).astype(int)
    hist = np.bincount(bins, minlength=int(np.ceil(cap.extent_mm[2]))+1)
    # 排除薄邻域的重复峰；先确定峰，再从连接片内重估高度，避免相邻侧面带偏。
    kernel = np.maximum(0., radius+1-np.abs(np.arange(-radius, radius+1)))
    scores = np.convolve(hist, kernel, mode="same")
    candidates = []
    for z in np.argsort(-scores):
        if len(candidates) == 24 or scores[z] < 70:
            break
        if z >= 3*radius and not any(abs(z-v) < max(7, 3*radius) for v in candidates):
            candidates.append(int(z))
    result = []
    for height in sorted(candidates):
        sel = np.abs(pts[:, 2]-height) <= radius
        xy, src = pts[sel], sources[sel]
        if len(xy) < 100:
            continue
        x, y = _indices(xy, pitch)
        occupied = np.zeros(size, np.uint8)
        occupied[y, x] = 1
        _, cc = cv2.connectedComponents(cv2.dilate(occupied, np.ones((5, 5), np.uint8)))
        parts = cc[y, x]
        for label in np.flatnonzero(np.bincount(parts) >= 100):
            keep = parts == label
            views = int(np.count_nonzero(np.bincount(src[keep]) >= 20))
            if views < 2:
                continue
            poly = cv2.convexHull(xy[keep, :2].copy())[:, 0, :]
            area = cv2.contourArea(poly)
            if (area < 3000 or np.ptp(poly, axis=0).min() < 30
                    or (occupied[cc == label].sum() * pitch*pitch) < .12*area):
                continue
            z0 = float(np.median(xy[keep, 2]))
            dz = all_pts[:, 2]-z0
            band = all_pts[(dz > max(5, 2*radius)) & (dz < max(38, 5*radius))]
            high = all_pts[dz > max(10, 4*radius)]
            mask = _inside(poly, size, pitch, 0)
            bx, by = _indices(band, pitch)
            hx, hy = _indices(high, pitch)
            count = int(mask[hy, hx].sum())
            if count < 35 or mask[by, bx].sum() < 20:
                continue
            result.append(Interface(z0, poly, views, count))
            if len(result) == 30:
                return result
    return result


def layer_map(cap, frame, planes, foreground):
    pitch, size = _canvas(cap)
    pts = frame.world[foreground]
    x, y = _indices(pts, pitch)
    codes = np.zeros(len(x), np.int32)
    band, height = -1, -np.inf
    for plane in planes:
        # 同高度相邻或相接的两个可见片不应使上方的同一件物品被竖切。
        if plane.height - height > cap.noise_mm:
            band += 1
            height = plane.height
        # 凸域只为判断上下层服务，不能用作占用或空闲证据。
        above = pts[:, 2] > plane.height + cap.noise_mm
        inside = _inside(plane.polygon, size, pitch)[y, x] > 0
        codes[inside & above] |= 1 << band
    result = np.zeros(foreground.shape, np.int32)
    result[foreground] = codes
    return result


def distinct_planes(planes, noise):
    """只报告落在同一高度唯一水平片上的上下关系；同高多片需要额外定位。"""
    bands = []
    for plane in planes:
        if not bands or plane.height - bands[-1][0].height > noise:
            bands.append([])
        bands[-1].append(plane)
    return [(i, group[0]) for i, group in enumerate(bands) if len(group) == 1]

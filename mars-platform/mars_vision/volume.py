"""首个深度返回之前才有通视证据。遮挡后方不能直接打空，连两个观测面也不等于填实。"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .identity import projection

UNKNOWN, SURFACE, SINGLE, CLEAR, INTERIOR, CONFLICT, SHADOW = range(7)
TITLES = ("未覆盖", "测到表面", "单向通视", "多向通视", "疑似物内", "观测矛盾", "遮挡未知")
# 两条穿过该位置的证据光线方向至少相差 12°。复制帧、原地转向不增加独立证据。
COS_LIMIT = np.cos(np.deg2rad(12.))


@dataclass
class Volume:
    cells: np.ndarray          # (nz, ny, nx)，每格状态码
    per_view: list[np.ndarray]
    shadows: list[np.ndarray]  # 0=无；-1=未分件障碍；正数=首个返回的实例
    votes: np.ndarray
    blocked: bool

    def summary(self, mask=None):
        values = self.cells if mask is None else self.cells[mask]
        return np.bincount(values.ravel(), minlength=len(TITLES)).tolist()


def _ray_evidence(frame, xyz, side, noise, assigned):
    """对整个体素的保守投影取最小深度；缺测、遮挡边及图像边缘不提供整格通视证据。"""
    state = np.zeros(len(xyz), np.uint8)
    shadow = np.zeros(len(xyz), np.int16)
    idx, x, y, z = projection(xyz, frame)
    cam = frame.cam
    hz = side/2 * np.abs(cam.axes[2]).sum()
    delta = z - frame.depth_mm[y, x]
    behind = delta > hz + noise
    front = assigned[y[behind], x[behind]]
    shadow[idx[behind]] = np.where(front > 0, front, -1)
    state[idx[behind]] = SHADOW
    keep = (delta < -hz-noise) & (z > hz+noise)
    if not keep.any():
        return state, shadow
    idx, x, y, z = idx[keep], x[keep], y[keep], z[keep]
    # |p'(x) - p(x)| <= half_side * || f*right - (u-cx)*forward ||_1 / (Z - hZ)
    # 包括半像素的量化偏差。朝相机伸出的最远角也须在首个表面之前。
    u, v, _ = cam.project(xyz[idx])
    fx, fy, cx, cy = cam.intrinsics
    ru = np.abs(fx*cam.axes[0] - (u-cx)[:, None]*cam.axes[2]).sum(axis=1)
    rv = np.abs(fy*cam.axes[1] - (v-cy)[:, None]*cam.axes[2]).sum(axis=1)
    radius = np.ceil(side*.5*np.maximum(ru, rv)/(z-hz) + .5)
    depth = np.where(frame.valid, frame.depth_mm, 0.).astype(np.float32)
    # 极近处单个体素可能遮掉大半幅图；跳过该帧的这种通视票，而不是任意截断核尺寸。
    for r in np.unique(radius[radius <= 32]).astype(int):
        use = radius == r
        kernel = np.ones((2*r+1, 2*r+1), np.uint8)
        nearest = cv2.erode(depth, kernel, borderType=cv2.BORDER_CONSTANT, borderValue=0)
        clear = nearest[y[use], x[use]] > z[use]+hz+noise
        state[idx[use][clear]] = SINGLE
    return state, shadow


def _get_hits(cap, f):
    valid = cap.in_region(f.world)
    pts = np.floor(f.world[valid] / cap.cell_mm).astype(np.int32)
    nx, ny, nz = cap.shape
    return (pts[:, 2]*ny + pts[:, 1])*nx + pts[:, 0]


def _enclosed(cap, tracks, shape):
    # 须沿至少两轴被同一条跨视角轨迹的观测面夹住；不从物品外接盒直接填空。
    inside = np.zeros(shape, bool)
    for tr in tracks:
        if len(tr.views) < 2 or tr.flags:
            continue
        loc = np.floor(tr.points[:, ::-1]/cap.cell_mm).astype(int)
        lo, hi = loc.min(axis=0), loc.max(axis=0) + 1
        block = np.zeros(hi-lo, bool)
        block[tuple((loc-lo).T)] = True
        bracket = np.zeros_like(block, dtype=np.uint8)
        for axis in range(3):
            ahead = np.logical_or.accumulate(block, axis=axis)
            behind = np.flip(np.logical_or.accumulate(np.flip(block, axis), axis=axis), axis)
            bracket += ahead & behind
        inside[tuple(slice(a, b) for a, b in zip(lo, hi))] |= bracket >= 2
    return inside


def volume(cap, assoc):
    shape = cap.shape[::-1]
    z, y, x = np.indices(shape, dtype=np.float32)
    xyz = (np.stack((x, y, z), axis=-1).reshape(-1, 3)+.5)*cap.cell_mm
    per_view, shadows = [], []
    multi = np.zeros(len(xyz), bool)
    for i, f in enumerate(cap.frames):
        state, shadow = _ray_evidence(f, xyz, cap.cell_mm, cap.noise_mm, assoc.maps[i])
        hits = _get_hits(cap, f)
        state[hits] = SURFACE
        shadow[hits] = 0
        # 有角度差的双证据才可称为多向通视，不能把近重复视图当作新证据。
        for j, previous in enumerate(per_view):
            test = (~multi) & (state == SINGLE) & (previous == SINGLE)
            if not test.any():
                continue
            a = cap.frames[j].cam.eye_mm - xyz[test]
            b = f.cam.eye_mm - xyz[test]
            multi[test] = (a*b).sum(axis=1) < COS_LIMIT*np.linalg.norm(a, axis=1)*np.linalg.norm(b, axis=1)
        per_view.append(state)
        shadows.append(shadow.reshape(shape))
    all_views = np.array(per_view)
    hits = (all_views == SURFACE).any(axis=0)
    votes = (all_views == SINGLE).sum(axis=0).astype(np.uint8)
    conflict = hits & (votes > 0)
    # 大量矛盾表示可能未对齐、物品发生移动等。禁用融合空位提示，不用票数淹没矛盾。
    blocked = bool(conflict.sum() >= max(8, hits.sum()*.01))
    cells = np.zeros(len(xyz), np.uint8)
    hidden = (all_views == SHADOW).any(axis=0)
    cells[hidden] = SHADOW
    if not blocked:
        cells[hidden & _enclosed(cap, assoc.tracks, shape).ravel()] = INTERIOR
    cells[votes > 0] = SINGLE
    if not blocked:
        cells[multi] = CLEAR
    cells[hits] = SURFACE
    cells[conflict] = CONFLICT
    return Volume(cells.reshape(shape), [v.reshape(shape) for v in per_view], shadows, votes.reshape(shape), blocked)

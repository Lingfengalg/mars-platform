"""仅用于合成对照。渲染器和评分器能看见物品清单，识别模块只接收 Capture。"""

from __future__ import annotations

from dataclasses import dataclass
from math import cos, radians, sin

import numpy as np

from mars_core.object_models import profile_vertices, template
from .capture import Camera, Capture, Frame


@dataclass(frozen=True)
class Piece:
    label: str
    profile: str
    dims: tuple
    center: tuple  # XY 中心、底高
    angle: float
    color: str

    def mesh(self):
        obj = template(self.profile)
        t = radians(self.angle)
        x, y, z = self.center
        points = profile_vertices(self.profile, self.dims)
        points[:, :2] = points[:, :2] @ np.array([[cos(t), sin(t)], [-sin(t), cos(t)]])
        points += [x, y, z + self.dims[2] / 2]
        return points, np.asarray(obj.triangles)


def inventory(concealed=True):
    # 前景两叠，后面有紧邻同款、只有把手露出的杯子和几乎完全被挡住的小罐。
    # 档案盒作为闭合薄壳；盒内有/无小件的两个实验必须得到完全相同的首层观测。
    items = [
        Piece("档案盒", "archive", (330, 222, 144), (245, 192, 0), 9, "297c82"),
        Piece("硬皮书", "book", (246, 158, 38), (244, 191, 144), -4, "c76b43"),
        Piece("笔记本", "book", (192, 115, 21), (247, 190, 182), 7, "485a85"),
        Piece("工具箱", "crate", (305, 204, 168), (688, 183, 0), -9, "d7a54a"),
        Piece("罐 A", "can", (86, 86, 132), (615, 187, 168), 0, "be5347"),
        Piece("杯子", "mug", (135, 96, 112), (773, 382, 0), -18, "5285ab"),
        Piece("瓶 A", "bottle", (88, 88, 247), (441, 383, 0), -8, "419a77"),
        Piece("瓶 B", "bottle", (88, 88, 247), (534, 395, 0), 8, "419a77"),
        Piece("按压瓶", "sprayer", (109, 80, 261), (331, 397, 0), -20, "5083b3"),
        Piece("后排小盒", "case", (224, 157, 106), (185, 507, 0), 14, "d7a54a"),
        Piece("罐 B", "can", (86, 86, 132), (641, 375, 0), 0, "be5347"),
        Piece("扳手", "spanner", (215, 46, 11), (460, 50, 0), -5, "637782"),
    ]
    if concealed:
        items.append(Piece("封闭盒内小罐", "can", (58, 58, 79), (245, 192, 9), 0, "be5347"))
    return items


POSITIONS = {
    "front": (475, -950, 290), "front_left": (-375, -675, 561),
    "front_right": (1350, -640, 510), "right": (1750, 350, 449),
    "rear": (586, 1540, 402), "rear_left": (-307, 1280, 655),
    "left": (-750, 340, 410), "high": (515, 105, 1450),
}


def look_at(eye, image_shape, *, target=(480., 311., 112.), focal_ratio=1.045):
    h, w = image_shape
    fwd = np.subtract(target, eye)
    fwd /= np.linalg.norm(fwd)
    right = np.cross(fwd, [0., 0., 1.])
    right /= np.linalg.norm(right)
    axes = np.vstack([right, np.cross(fwd, right), fwd])
    return Camera(np.asarray(eye, dtype=float), axes,
                  np.array([w*focal_ratio, w*focal_ratio, (w-1)*.5, (h-1)*.5]))


def _raster(cam, item, h, w):
    """向量化三角形像素覆盖，透视校正倒深度，不靠投影外接框判断可见性。"""
    depth = np.full((h, w), np.inf, np.float32)
    rgb = np.zeros((h, w, 3), np.uint8)
    points, faces = item.mesh()
    x, y, z = cam.project(points)
    corners = np.column_stack([x, y, z])[faces]
    triangles = points[faces]
    normals = np.cross(triangles[:, 1]-triangles[:, 0], triangles[:, 2]-triangles[:, 0])
    normals /= np.maximum(1e-9, np.linalg.norm(normals, axis=1, keepdims=True))
    normals *= np.where(np.sum(normals * (cam.eye_mm - triangles[:, 0]), axis=1) < 0, -1, 1)[:, None]
    light = np.clip(.84 + normals @ [-.21, -.16, .26], .58, 1.16)
    base = np.asarray(list(bytes.fromhex(item.color)), dtype=float)
    factors = {"rim": .9, "dark": .6, "light": 1.35, "rubber": .65, "metal": 1.15}
    finish = np.repeat([factors.get(s.material, 1.) for s in template(item.profile).sections],
                       [s.faces for s in template(item.profile).sections])
    colors = np.clip(base * (light * finish)[:, None], 0, 255).astype(np.uint8)
    lo = np.maximum(0, np.ceil(corners[:, :, :2].min(axis=1)).astype(int))
    hi = np.minimum([w, h], 1+np.floor(corners[:, :, :2].max(axis=1)).astype(int))
    for i in np.flatnonzero((hi > lo).all(axis=1) & (corners[:, :, 2] > 0).all(axis=1)):
        (x0, y0, a), (x1, y1, b), (x2, y2, c) = corners[i]
        det = (y1-y2)*(x0-x2) + (x2-x1)*(y0-y2)
        if abs(det) < 1e-7:
            continue
        l, t = lo[i]
        r, bot = hi[i]
        dv, du = np.ogrid[t:bot, l:r]
        u, v = du-x2, dv-y2
        s = ((y1-y2)*u + (x2-x1)*v)/det
        k = ((y2-y0)*u + (x0-x2)*v)/det
        inv = s/a + k/b + (1-s-k)/c
        old = depth[t:bot, l:r]
        hit = (s >= -1e-8) & (k >= -1e-8) & (s+k <= 1+1e-8) & (inv > 1/old)
        old[hit] = 1/inv[hit]
        rgb[t:bot, l:r][hit] = colors[i]
    return depth, rgb


def render(items, cam, shape):
    h, w = shape
    rgb = np.full((h, w, 3), [232, 238, 239], np.uint8)
    v, u = np.indices(shape, dtype=float)
    rays = cam.rays(u, v)
    depth = -cam.eye_mm[2] / np.minimum(rays[..., 2], -1e-6)
    ground = cam.eye_mm + depth[..., None]*rays
    inside = (np.abs(ground[..., 0]-480) <= 566) & (np.abs(ground[..., 1]-320) <= 382)
    depth[~inside] = np.inf
    # 只有拍到的台面提供深度，背景无穷远绝不等同于空旷。
    shade = np.zeros(shape)
    masks = np.zeros(shape, np.int32)
    isolates = []
    for idx, item in enumerate(items, 1):
        dist, texture = _raster(cam, item, h, w)
        isolates.append(dist)
        hit = dist < depth
        depth[hit] = dist[hit]
        rgb[hit] = texture[hit]
        masks[hit] = idx
        x, y, bottom = item.center
        if bottom == 0:
            width, length, _ = item.dims
            norm = ((ground[..., 0]-x-7)/(.52*width))**2 + ((ground[..., 1]-y-5)/(.55*length))**2
            shade += .27*np.exp(-norm)
    floor = inside & (masks == 0)
    shade += .016 * (np.cos(ground[..., 0]*np.pi/50)**22 + np.cos(ground[..., 1]*np.pi/50)**22)
    rgb[floor] = np.clip([211, 203, 185]*(1-shade[floor, None]), 0, 255)
    depth[~np.isfinite(depth)] = 0
    return depth.astype(np.float32), rgb, masks, np.array(isolates)


def capture_study(*, views=None, shape=(300, 480), seed=2416, concealed=True, jitter=.48,
                  dropout=.012, masks=False, grayscale=False, truth=False):
    """默认不提供任何分件掩码。仅对照组允许用乱序的真值可见片段。"""
    items = inventory(concealed)
    frames, oracle = [], {}
    for view in (POSITIONS if views is None else views):
        cam = look_at(POSITIONS[view], shape)
        z, color, visible, isolates = render(items, cam, shape)
        if truth:
            oracle[view] = (visible, isolates)
        rng = np.random.default_rng(seed + list(POSITIONS).index(view))
        confidence = (z > 0).astype(np.float32)
        if dropout:
            confidence[rng.random(shape) < dropout] = .1
        if jitter:
            z[z > 0] += rng.normal(0, jitter, np.count_nonzero(z))
        if grayscale:
            color[:] = color.mean(axis=-1, keepdims=True)
        rgb = np.clip(color + rng.normal(0, 1.25, color.shape), 0, 255).astype(np.uint8)
        local = None
        if masks:
            lut = np.r_[0, rng.choice(np.arange(10, 999), 30, replace=False)]
            local = lut[visible].astype(np.uint16)
        frames.append(Frame(view, cam, rgb, z, confidence, local))
    capture = Capture("clutter_rgbd", (960., 640., 400.), 10., 1., tuple(frames), max(2., jitter*3.5))
    capture.validate()
    return (capture, oracle, items) if truth else capture

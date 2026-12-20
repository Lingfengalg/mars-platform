"""Automatic D / L2.5 for one flat, unoccluded white A4 on the work surface."""
from dataclasses import dataclass, replace

import cv2
import numpy as np

from .capture import Camera, Capture, Frame
from .fragments import _components

# User-selected inspection windows. Not a measurement of room boundaries.
AREAS = {"desk": (1200, 960, 720, 16), "floor": (2400, 1920, 1440, 32)}
PAPER_HELP = ("未能在不同角度确认同一张 A4。把一张白色 A4 平铺在物堆旁同一深色平面，"
              "不要挡角；从左右斜上方各补拍，让四角在至少 3 张里完整可见。")


class ScanError(ValueError):
    """Only messages suitable for display to the phone."""


@dataclass
class Sheet:
    view: int
    corners: np.ndarray
    normal: np.ndarray
    scale: float
    error: float
    residual: float

    @property
    def center(self):
        return self.corners.mean(0)


def unit(a):
    return a / max(np.linalg.norm(a), 1e-10)


def quads(rgb):
    h, w = rgb.shape[:2]
    low, high = rgb.min(2), rgb.max(2)
    neutral = high-low < 45
    seen = []
    for threshold in (220, 190, 155, 125):
        binary = ((low >= threshold) & neutral).astype("u1")
        contours, _ = cv2.findContours(binary, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for c in sorted(contours, key=cv2.contourArea, reverse=True)[:30]:
            area = cv2.contourArea(c)
            if not .004*h*w < area < .45*h*w:
                continue
            q = cv2.approxPolyDP(c, .022*cv2.arcLength(c, True), True).reshape(-1, 2)
            if len(q) != 4 or not cv2.isContourConvex(q) or (q < 2).any() or (q >= [w-2, h-2]).any():
                continue
            if abs(cv2.contourArea(q)/area - 1) > .13 or np.linalg.norm(q-np.roll(q, 1, 0), axis=1).min() < 9:
                continue
            if any(np.linalg.norm(q.mean(0)-p) < 4 for p in seen):
                continue
            mask = cv2.fillConvexPoly(np.zeros_like(binary), q, 1)
            if binary[mask > 0].mean() < .78:
                continue
            seen.append(q.mean(0))
            yield q, cv2.erode(mask, np.ones((5, 5), "u1")).astype(bool)


def sheet(view, cam, q, points):
    if len(points) < 60:
        return None
    # Fit depth inside the paper; sampling the corners directly would import edge jumps.
    for iteration in range(2):
        center = np.median(points, 0)
        _, _, vt = np.linalg.svd(points-center, full_matrices=False)
        n = vt[-1]
        residual = np.abs((points-center) @ n)
        if iteration == 0:
            points = points[residual <= np.percentile(residual, 85)]
    if n @ (cam.eye_mm-center) < 0:
        n = -n
    rays = cam.rays(*q.T)
    if (rays @ n > -.13).any():
        return None
    corners = cam.eye_mm + rays * (((center-cam.eye_mm) @ n)/(rays @ n))[:, None]
    edges = np.roll(corners, -1, axis=0)-corners
    lengths = np.linalg.norm(edges, axis=1)
    long, short = sorted((lengths[::2].mean(), lengths[1::2].mean()), reverse=True)
    ratios = np.abs(lengths[:2]/lengths[2:] - 1)
    directions = edges/lengths[:, None]
    skew = np.abs((directions*np.roll(directions, 1, 0)).sum(1)).max()
    error = max(abs(long/short/(297/210)-1), ratios.max(), skew)
    scale = float(np.mean((297/long, 210/short)))
    deviation = np.percentile(residual, 90)*scale
    if error > .20 or deviation > 10:
        return None
    return Sheet(view, corners, n, scale, float(error), float(deviation))


def consensus(papers, cameras):
    groups = []
    for ref in papers:
        best = {}
        for p in papers:
            if (np.linalg.norm(ref.center-p.center)*ref.scale < 43 and ref.normal @ p.normal > .97
                    and abs(ref.scale/p.scale-1) < .14):
                if p.view not in best or p.error < best[p.view].error:
                    best[p.view] = p
        matches = list(best.values())
        if len(matches) < 2:
            continue
        dirs = [unit(cameras[p.view].eye_mm-ref.center) for p in matches]
        if (np.array(dirs) @ np.array(dirs).T).min() > np.cos(np.deg2rad(12)):
            continue
        groups.append(matches)
    if not groups:
        raise ScanError(PAPER_HELP)
    groups.sort(key=lambda g: (-len(g), np.mean([p.error for p in g])))
    winner = groups[0]
    for g in groups[1:]:
        if len(g) >= len(winner) and np.linalg.norm(g[0].center-winner[0].center)*winner[0].scale > 90:
            raise ScanError("发现多个相似白色矩形，无法确认尺度。请只保留一张清晰可见的 A4 参照。")
    return winner


def register(rgb, depth, conf, intrinsics, extrinsics, capture_id, area):
    """Input = one DA3 prediction; arbitrary ray-pose units until the A4 fit succeeds."""
    n, h, w = depth.shape
    if (not 4 <= n <= 12 or rgb.shape != (n, h, w, 3) or conf.shape != depth.shape
            or intrinsics.shape != (n, 3, 3) or extrinsics.shape not in ((n, 3, 4), (n, 4, 4))
            or not all(np.isfinite(v).all() for v in (intrinsics, extrinsics))):
        raise ScanError("重建输出未对齐，请检查相机参数。")
    v, u = np.indices((h, w))
    papers, cameras, weights, targets = [], [], [], []
    for i, (k, ext) in enumerate(zip(intrinsics, extrinsics)):
        r = ext[:3, :3].astype(float)
        if not np.allclose(r @ r.T, np.eye(3), atol=.005) or np.linalg.det(r) < .99:
            raise ScanError("相机旋转异常，请换机位补拍。")
        a, _, b = np.linalg.svd(r)
        r = a @ b
        cam = Camera(-r.T @ ext[:3, 3], r, np.array([k[0, 0], k[1, 1], k[0, 2], k[1, 2]], float))
        cameras.append(cam)
        good = np.isfinite(depth[i]) & (depth[i] > 0) & np.isfinite(conf[i]) & (conf[i] > 0)
        if good.mean() < .08:
            raise ScanError(f"第 {i+1} 张有效深度不足，请换个角度拍清物堆。")
        # A relative quality ranking, NOT a calibrated probability.
        lo, hi = np.percentile(conf[i][good], [12, 90])
        weight = np.where(good, np.clip(.45 + .55*(conf[i]-lo)/max(1e-7, hi-lo), 0, 1), 0)
        weights.append(weight.astype("f4"))
        xyz = cam.eye_mm + cam.rays(u, v)*depth[i, ..., None]
        center = (abs(u-w/2) < w*.12) & (abs(v-h/2) < h*.12) & good
        if center.any():
            targets.append(np.median(xyz[center], 0))
        for q, mask in quads(rgb[i]):
            p = sheet(i, cam, q, xyz[mask & good])
            if p:
                papers.append(p)
    matches = consensus(papers, cameras)
    scale = float(np.median([p.scale for p in matches]))
    if not targets or not 0 < scale < 1e9:
        raise ScanError(PAPER_HELP)
    up = unit(np.median([p.normal for p in matches], 0))
    right = unit(np.cross(cameras[0].axes[2], up))
    if abs(cameras[0].axes[2] @ up) > .95:
        right = unit(np.cross(-cameras[0].axes[1], up))
    basis = np.stack([right, np.cross(up, right), up])
    centers = np.array([p.center for p in matches]) @ basis.T * scale
    length, width, height, side = AREAS[area]
    origin = np.median(targets, 0) @ basis.T * scale - [length/2, width/2, 0]
    origin[2] = np.median(centers[:, 2])
    spread = float(np.linalg.norm(centers-np.median(centers, 0), axis=1).max())
    noise = float(max(6, spread, max(p.residual for p in matches)*2, side*.60))
    if spread > 32 or np.ptp(centers[:, 2]) > 29.7:
        raise ScanError("不同角度的 A4 平面偏差过大，确认纸张贴平且物品没有移动后重拍。")
    frames = []
    for i, cam in enumerate(cameras):
        c = Camera(cam.eye_mm @ basis.T*scale-origin, cam.axes @ basis.T, cam.intrinsics)
        if c.eye_mm[2] < 30:
            raise ScanError("有机位落在工作面下方。请确认纸张放在物品所在面，所有照片从上方拍摄。")
        z = np.where(weights[i] > 0, depth[i]*scale, 0)
        valid = (z > 0) & (z <= 100000)
        frames.append(Frame(f"V{i+1:02}", c, rgb[i], np.where(valid, z, 0).astype("f4"),
                            np.where(valid, weights[i], 0).astype("f4")))
    cap = Capture(capture_id, (length, width, height), side, scale, tuple(frames), noise)
    try:
        cap.validate()
    except ValueError as exc:
        raise ScanError("相机或深度未通过检查。请保持 1× 焦段，增加照片间的重叠区域。") from exc
    return cap, dict(reference="A4", units="mm", scale_mm_per_unit=scale,
                     views=[p.view+1 for p in matches], center_spread_mm=round(spread, 1),
                     height_verified=False, extent_mm=cap.extent_mm)


NAMES = {"bottle": "瓶子", "cup": "杯子", "wine glass": "高脚杯", "bowl": "碗", "book": "书",
         "laptop": "笔记本电脑", "cell phone": "手机", "mouse": "鼠标", "remote": "遥控器",
         "keyboard": "键盘", "scissors": "剪刀", "backpack": "背包", "handbag": "手提包",
         "suitcase": "箱包", "clock": "钟表", "vase": "花瓶", "banana": "香蕉", "apple": "苹果",
         "toothbrush": "牙刷", "knife": "刀", "spoon": "勺", "fork": "叉", "umbrella": "雨伞"}


def segment(cap, predictions):
    """Separate detected instances; retain geometric candidates even outside COCO."""
    frames, classes = [], {}
    for i, (f, detections) in enumerate(zip(cap.frames, predictions, strict=True)):
        foreground = cap.in_region(f.world) & (f.world[..., 2] > cap.noise_mm*1.4)
        ids = np.zeros_like(f.depth_mm, dtype=np.uint16)
        number = 0
        for name, score, mask in detections:
            if name in ("person", "dining table", "chair", "couch", "bed", "N/A"):
                continue
            keep = mask & foreground & (ids == 0)
            if keep.sum() >= 35:
                number += 1
                ids[keep] = number
                classes[i, number] = (NAMES.get(name, name), score)
        # Do not discard a wrench just because the semantic model lacks that class.
        remaining = foreground & (ids == 0)
        groups, counts, candidates = _components(f, remaining, cap.noise_mm, np.zeros_like(ids))
        for group in candidates:
            if counts[group] < max(70, ids.size*.0008) or number >= 36:
                break
            number += 1
            ids[groups == group] = number
        frames.append(replace(f, labels=ids))
    return replace(cap, frames=tuple(frames)).validate(), classes

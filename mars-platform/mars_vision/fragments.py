"""单帧可见片段，不用相邻帧框追踪。光线断层可将一个粘连掩码切成多个局部片段。"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import importlib.util
from pathlib import Path

import cv2
import numpy as np

from .capture import Capture, Frame
from .interfaces import layer_map


@lru_cache(maxsize=1)
def _projector():
    # 与 A/B 的原图反查共用代码；此处输入已经在点图网格，不猜原图裁剪和缩放。
    path = Path(__file__).resolve().parents[2] / "ai-storage-assistant/integration_lab/pixel_to_3d_map.py"
    if not path.is_file():
        raise ValueError("缺团队 pixel_to_3d_map.py，不能跳过反查直接用二维框")
    spec = importlib.util.spec_from_file_location("mars_registered_mapper", path)
    mod = importlib.util.module_from_spec(spec)
    # 模块定义 dataclass 时需要注册其名字，不改变应用及外部工具的搜索路径。
    import sys
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@dataclass
class Fragment:
    idx: int
    frame: int
    mask_no: int
    level: int
    pixels: int
    n_core: int
    xyz: np.ndarray
    color: np.ndarray


@dataclass
class Layer:
    frame: Frame
    ids: np.ndarray
    core: np.ndarray
    foreground: np.ndarray
    fragments: list[Fragment]
    rejected: int


def chroma(rgb):
    floats = rgb.astype(np.float32)
    return floats / np.maximum(1., floats.sum(axis=-1, keepdims=True))


def _components(frame, foreground, noise, level):
    # 在 2H×2W 网格的边上表示 4 邻接关系，不以「框有重叠」或「同颜色」认定同一物体。
    h, w = foreground.shape
    graph = np.zeros((2*h-1, 2*w-1), np.uint8)
    graph[::2, ::2] = foreground
    shade = chroma(frame.rgb)
    fx, fy, _, _ = frame.cam.intrinsics

    def edge(left, right, focal):
        dist = np.linalg.norm(frame.world[left]-frame.world[right], axis=-1)
        pitch = np.minimum(frame.depth_mm[left], frame.depth_mm[right])/focal
        limit = np.maximum(2.6*noise, np.minimum(26., 4.7*pitch))
        ok = foreground[left] & foreground[right] & (dist <= limit)
        ok &= level[left] == level[right]
        if frame.labels is not None:
            ok &= frame.labels[left] == frame.labels[right]
        else:
            color = np.linalg.norm(shade[left]-shade[right], axis=-1)
            ok &= color < .090
        return ok

    graph[::2, 1::2] = edge(np.s_[:, :-1], np.s_[:, 1:], fx)
    graph[1::2, ::2] = edge(np.s_[:-1, :], np.s_[1:, :], fy)
    n, parts = cv2.connectedComponents(graph, connectivity=4)
    labels = parts[::2, ::2].copy()
    counts = np.bincount(labels.ravel(), minlength=n)
    counts[0] = 0
    # 干扰特别多的拍摄不尝试对每个噪点分配一个物品号。
    selected = np.flatnonzero(counts >= 20)
    return labels, counts, sorted(selected, key=lambda j: (-counts[j], j))[:128]


def fragments(cap: Capture, erode_px=1, planes=()):
    if erode_px not in (1, 2):
        raise ValueError("物品反查必须内缩 1–2 像素")
    p2m = _projector()
    layers, total = [], 0
    for view, f in enumerate(cap.frames):
        # 误差带沿光轴给出。贴地薄物不能因为低视角的轴向噪声被整件抹掉。
        vertical = np.abs((f.world[..., 2]-f.cam.eye_mm[2]) / np.maximum(1., f.depth_mm))
        floor_band = np.maximum(1., cap.noise_mm * np.maximum(.35, vertical))
        foreground = cap.in_region(f.world) & (f.world[..., 2] > floor_band) & f.valid
        if f.labels is not None:
            foreground &= f.labels > 0
        level = layer_map(cap, f, planes, foreground)
        local, size, selected = _components(f, foreground, cap.noise_mm, level)
        obj = p2m.RunPointmapBundle(
            Path("."), cap.capture_id, "registered", "mm", "identity",
            f.world[None], f.confidence[None], f.rgb[None], [f.view],
            {f.view: (0, {"scale_x": 1., "scale_y": 1., "crop_x": 0., "crop_y": 0.})}, {})
        m = obj.map_orig_mask_to_model(f.view, foreground, erode_px=erode_px)
        # 一次腐蚀所有实例；同时去掉两个相邻实例的交界以及传感器边界。
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*erode_px+1,)*2)
        values = local.astype(np.float32)
        m &= (cv2.erode(values, kernel, borderType=cv2.BORDER_CONSTANT, borderValue=0) == values)
        m &= cv2.dilate(values, kernel) == values
        jump = p2m.compute_pointmap_jump_map(f.world)
        m &= f.valid & np.isfinite(jump) & (jump <= 28.)
        ids = np.zeros_like(local)
        core = np.zeros_like(local)
        parts = []
        for label in selected:
            pixels = local == label
            good = pixels & m
            if good.sum() < 5:
                continue
            confidence = f.confidence[good]
            if np.ptp(confidence) > 1e-6:
                good &= f.confidence >= np.quantile(confidence, .20)
            n = int(good.sum())
            if n < 5:
                continue
            total += 1
            if total > 480:
                raise ValueError("碎片过多，请缩小当前分析范围或补充分件掩码")
            ids[pixels] = total
            core[good] = total
            points = obj.world_points[0][good]
            # 确定性等距抽样；不将点数当作真实物体大小。
            step = max(1, (len(points) + 7999) // 8000)
            points = points[::step]
            color = np.median(f.rgb[good][::step], axis=0)
            mask = int(f.labels[good][0]) if f.labels is not None else 0
            parts.append(Fragment(total, view, mask, int(level[good][0]), int(size[label]), n, points, color))
        layers.append(Layer(f, ids, core, foreground, parts, int(np.count_nonzero(foreground & (ids == 0)))))
    return layers

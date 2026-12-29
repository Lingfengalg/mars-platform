"""显式毫米、针孔内外参、同一采集批次。仅接受已经去畸变并在点图像素上配准的输入。"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
import re

import numpy as np

MIN_CONF = .45


@dataclass(frozen=True, eq=False)
class Camera:
    # u 向右，v 向下；第三个相机轴指向景物。axes 的行是三个轴在世界空间的方向。
    eye_mm: np.ndarray
    axes: np.ndarray
    intrinsics: np.ndarray  # fx, fy, cx, cy；整数像素中心

    def project(self, xyz):
        local = (xyz - self.eye_mm) @ self.axes.T
        fx, fy, cx, cy = self.intrinsics
        z = local[..., 2]
        inv = 1 / np.maximum(z, 1e-6)
        return local[..., 0]*fx*inv + cx, local[..., 1]*fy*inv + cy, z

    def rays(self, u, v):
        fx, fy, cx, cy = self.intrinsics
        return np.stack(((u-cx)/fx, (v-cy)/fy, np.ones_like(u)), axis=-1) @ self.axes

    def validate(self, w, h):
        for value, shape in ((self.eye_mm, (3,)), (self.axes, (3, 3)), (self.intrinsics, (4,))):
            if value.shape != shape or not np.isfinite(value).all():
                raise ValueError("缺少相机内参、光心或三轴方向")
        fx, fy, cx, cy = self.intrinsics
        if not (w/5 <= fx <= 20*w and h/5 <= fy <= 20*h and 0 <= cx < w and 0 <= cy < h):
            raise ValueError("焦距或主点不在支持范围内，核对裁剪与缩放")
        if (np.abs(self.eye_mm).max() > 100000 or np.linalg.det(self.axes) < .999
                or not np.allclose(self.axes @ self.axes.T, np.eye(3), atol=1e-4)):
            raise ValueError("相机位姿必须采用右手正交旋转与毫米光心")


@dataclass(frozen=True, eq=False)
class Frame:
    view: str
    cam: Camera
    rgb: np.ndarray
    depth_mm: np.ndarray  # 光轴深度，不是与相机的欧氏距离；0 或 NaN 表示缺测
    confidence: np.ndarray  # 必须由提供方给出 [0, 1] 的可用度，不能由检测框得分代替
    labels: np.ndarray | None = None  # 当前视角的实例掩码，0 是背景；跨视角编号无意义

    @cached_property
    def valid(self):
        return (np.isfinite(self.depth_mm) & (self.depth_mm > 0) & (self.confidence >= MIN_CONF))

    @cached_property
    def world(self):
        v, u = np.indices(self.depth_mm.shape, dtype=np.float32)
        xyz = self.cam.eye_mm + self.cam.rays(u, v) * np.where(self.valid, self.depth_mm, 0)[..., None]
        xyz[~self.valid] = np.nan
        return xyz.astype(np.float32)


@dataclass(frozen=True, eq=False)
class Capture:
    capture_id: str
    extent_mm: tuple[float, float, float]  # 桌面或地面左前角为原点，仅诊断该长宽高范围
    cell_mm: float
    scale_mm_per_unit: float  # 已应用的 D 标定比例，仅作留痕
    frames: tuple[Frame, ...]
    noise_mm: float = 2.5  # 单视角深度误差带，实际使用须按设备和配准质量提供

    @property
    def shape(self):
        return tuple(int(round(x / self.cell_mm)) for x in self.extent_mm)

    def validate(self):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", self.capture_id):
            raise ValueError("需提供唯一匿名批次编号")
        dims = np.asarray(self.extent_mm, dtype=float)
        if (dims.shape != (3,) or not np.isfinite(dims).all() or dims.min() < 20 or dims.max() > 20000
                or not 3 <= self.cell_mm <= 100 or not .1 <= self.noise_mm <= 60
                or not 0 < self.scale_mm_per_unit < 1e9):
            raise ValueError("检查毫米分析边界、体素边长、误差带与已应用的标定比例")
        shape = self.shape
        if (not np.allclose(dims/self.cell_mm, shape, rtol=0, atol=1e-5)
                or np.prod(shape) > 450000 or min(shape) < 2 or max(shape) > 360):
            raise ValueError("范围须为体素边长的整数倍，每轴 2–360 格，总数不超过 45 万")
        if (not 1 <= len(self.frames) <= 12 or len(set(f.view for f in self.frames)) != len(self.frames)
                or len({f.labels is None for f in self.frames}) != 1):
            raise ValueError("需 1–12 个不重名视角，不能混用有掩码和无掩码的帧")
        resolution = self.frames[0].depth_mm.shape
        if len(resolution) != 2:
            raise ValueError("深度必须是二维光轴深度图")
        h, w = resolution
        if min(h, w) < 48 or max(h, w) > 1400 or h*w*len(self.frames) > 2500000:
            raise ValueError("每轴 48–1400，所有视角合计不超过 250 万像素")
        for f in self.frames:
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", f.view):
                raise ValueError("视角编号只允许字母、数字、短线和下划线")
            f.cam.validate(w, h)
            if (f.rgb.shape != (h, w, 3) or f.rgb.dtype != np.uint8 or f.depth_mm.shape != (h, w)
                    or f.confidence.shape != (h, w) or not np.isfinite(f.confidence).all()
                    or f.confidence.min() < 0 or f.confidence.max() > 1):
                raise ValueError("RGB、深度和 [0,1] 置信图需在同一像素网格")
            if (np.isinf(f.depth_mm).any() or (f.depth_mm < 0).any() or (f.depth_mm > 100000).any()
                    or not f.valid.any()):
                raise ValueError("深度值错误，或没有可信的深度像素")
            if f.labels is not None and (f.labels.shape != resolution or f.labels.dtype.kind not in "iu"
                                         or f.labels.min() < 0 or f.labels.max() > 65535
                                         or len(np.unique(f.labels)) > 129):
                raise ValueError("掩码应是同尺寸非负整数图，每帧最多 128 个局部实例")
        return self

    def in_region(self, xyz):
        return ((xyz >= 0) & (xyz < self.extent_mm)).all(axis=-1)
